from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import AppError
from app.models import (
    Paper,
    PaperSource,
    LibraryPdfVersion,
    Project,
    ProjectPaperLink,
    SearchRun,
    compute_schema_hash,
    default_extraction_schema_copy,
)
from app.schemas import (
    CreateProjectRequest,
    DuplicateProjectRequest,
    ProjectDetail,
    ProjectSummary,
    SchemaField,
    UpdateProjectRequest,
)
from app.services import dashboard as dashboard_service


def _safe_project_dir(data_dir: Path, project_id: int) -> Path:
    base = (data_dir / "projects").resolve()
    target = (base / str(project_id)).resolve()
    if not target.is_relative_to(base):
        raise AppError(400, "INVALID_PATH", "Đường dẫn thư mục dự án không hợp lệ.")
    return target


def validate_schema_fields(fields: list[SchemaField]) -> list[dict[str, Any]]:
    if not fields:
        raise AppError(
            status_code=422,
            code="INVALID_SCHEMA",
            message="Schema bóc tách phải có tối thiểu 1 trường dữ liệu.",
        )
    seen: set[str] = set()
    serialized: list[dict[str, Any]] = []
    for f in fields:
        if f.key in seen:
            raise AppError(
                status_code=422,
                code="INVALID_SCHEMA",
                message=f"Trùng tên trường '{f.key}' trong schema bóc tách.",
                details={"duplicate_key": f.key},
            )
        seen.add(f.key)
        serialized.append(f.model_dump())
    return serialized


def _to_summary(
    db: Session,
    project: Project,
    *,
    metrics: dashboard_service.ProjectActivityMetrics | None = None,
) -> ProjectSummary:
    resolved = metrics or dashboard_service.compute_project_metrics(db, project)
    return ProjectSummary(
        id=project.id,
        name=project.name,
        research_question=project.research_question,
        inclusion_criteria=project.inclusion_criteria,
        exclusion_criteria=project.exclusion_criteria,
        extraction_schema_hash=project.extraction_schema_hash,
        paper_count=resolved.paper_count,
        included_count=resolved.included_count,
        pdf_count=resolved.pdf_count,
        extracted_count=resolved.extracted_count,
        pending_screening_count=resolved.pending_screening_count,
        created_at=project.created_at,
        updated_at=project.updated_at,
        last_activity_at=resolved.last_activity_at,
    )


def _to_detail(db: Session, project: Project) -> ProjectDetail:
    summary = _to_summary(db, project)
    fields = [SchemaField.model_validate(item) for item in project.extraction_schema]
    return ProjectDetail(**summary.model_dump(), extraction_schema=fields)


def get_project_or_404(db: Session, project_id: int) -> Project:
    proj = db.get(Project, project_id)
    if proj is None:
        raise AppError(
            status_code=404,
            code="PROJECT_NOT_FOUND",
            message=f"Không tìm thấy dự án #{project_id}.",
        )
    return proj


def list_projects(db: Session) -> list[ProjectSummary]:
    projects = list(
        db.execute(select(Project).order_by(Project.created_at.asc(), Project.id.asc()))
        .scalars()
        .all()
    )
    metrics_map = dashboard_service.compute_project_metrics_batch(db, projects)
    return [_to_summary(db, p, metrics=metrics_map[p.id]) for p in projects]


def get_project_detail(db: Session, project_id: int) -> ProjectDetail:
    proj = get_project_or_404(db, project_id)
    return _to_detail(db, proj)


def create_project(db: Session, body: CreateProjectRequest) -> ProjectDetail:
    schema_dicts = (
        validate_schema_fields(body.extraction_schema)
        if body.extraction_schema is not None
        else default_extraction_schema_copy()
    )
    proj = Project(
        name=body.name.strip(),
        research_question=body.research_question,
        inclusion_criteria=body.inclusion_criteria,
        exclusion_criteria=body.exclusion_criteria,
        extraction_schema=schema_dicts,
        extraction_schema_hash=compute_schema_hash(schema_dicts),
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return _to_detail(db, proj)


def update_project(
    db: Session, project_id: int, body: UpdateProjectRequest
) -> ProjectDetail:
    proj = get_project_or_404(db, project_id)
    if body.name is not None:
        proj.name = body.name.strip()
    if "research_question" in body.model_fields_set:
        proj.research_question = body.research_question
    if "inclusion_criteria" in body.model_fields_set:
        proj.inclusion_criteria = body.inclusion_criteria
    if "exclusion_criteria" in body.model_fields_set:
        proj.exclusion_criteria = body.exclusion_criteria
    if body.extraction_schema is not None:
        schema_dicts = validate_schema_fields(body.extraction_schema)
        proj.extraction_schema = schema_dicts
        proj.extraction_schema_hash = compute_schema_hash(schema_dicts)
    db.commit()
    db.refresh(proj)
    return _to_detail(db, proj)


def duplicate_project(
    db: Session,
    settings: Settings,
    project_id: int,
    body: DuplicateProjectRequest | None = None,
) -> ProjectDetail:
    src = get_project_or_404(db, project_id)
    req = body or DuplicateProjectRequest()
    new_name = req.name.strip() if req.name else f"{src.name} (bản sao)"[:120]

    schema_copy = [dict(item) for item in src.extraction_schema]
    clone = Project(
        name=new_name,
        research_question=src.research_question,
        inclusion_criteria=src.inclusion_criteria,
        exclusion_criteria=src.exclusion_criteria,
        extraction_schema=schema_copy,
        extraction_schema_hash=src.extraction_schema_hash,
    )
    db.add(clone)
    db.flush()

    if req.include_papers:
        run_id_map: dict[int, int] = {}
        src_runs = (
            db.execute(select(SearchRun).where(SearchRun.project_id == src.id).order_by(SearchRun.id.asc()))
            .scalars()
            .all()
        )
        for r in src_runs:
            cloned_status = "failed" if r.status in ("queued", "running") else r.status
            nr = SearchRun(
                project_id=clone.id,
                created_at=r.created_at,
                started_at=r.started_at,
                finished_at=r.finished_at,
                status=cloned_status,
                keyword=r.keyword,
                boolean_query=r.boolean_query,
                run_fingerprint=r.run_fingerprint,
                sources=list(r.sources),
                year_from=r.year_from,
                year_to=r.year_to,
                min_citations=r.min_citations,
                only_open_access=r.only_open_access,
                dedup_enabled=r.dedup_enabled,
                max_results=r.max_results,
                progress_json=dict(r.progress_json),
                n_identified_total=r.n_identified_total,
                n_by_source=dict(r.n_by_source),
                n_duplicates=r.n_duplicates,
                n_existing_skipped=r.n_existing_skipped,
                n_new=r.n_new,
                n_filtered_out=r.n_filtered_out,
                error=r.error,
                source_errors=dict(r.source_errors) if r.source_errors else None,
                api_versions=dict(r.api_versions) if r.api_versions else None,
                cancel_requested=False,
            )
            db.add(nr)
            db.flush()
            run_id_map[r.id] = nr.id

        src_papers = (
            db.execute(
                select(Paper)
                .where(Paper.project_id == src.id)
                .order_by(Paper.id.asc())
            )
            .scalars()
            .all()
        )
        paper_id_map: dict[int, int] = {}
        dup_pairs: list[tuple[Paper, int]] = []
        clone_pdf_dir = _safe_project_dir(settings.data_dir, clone.id) / "pdfs"

        for p in src_papers:
            np = Paper(
                project_id=clone.id,
                doi=p.doi,
                title=p.title,
                title_norm=p.title_norm,
                year=p.year,
                authors=list(p.authors),
                venue=p.venue,
                abstract=p.abstract,
                citations=p.citations,
                is_open_access=p.is_open_access,
                oa_url=p.oa_url,
                screening_status=p.screening_status,
                screening_reason=p.screening_reason,
                status=p.status,
                duplicate_similarity=p.duplicate_similarity,
                pdf_error=p.pdf_error,
                markdown_content=p.markdown_content,
                extracted_json=dict(p.extracted_json) if p.extracted_json else None,
                extraction_schema_hash=p.extraction_schema_hash,
                extraction_edited=p.extraction_edited,
                extraction_error=p.extraction_error,
                truncated_for_llm=p.truncated_for_llm,
                first_run_id=run_id_map.get(p.first_run_id) if p.first_run_id else None,
                deleted_at=p.deleted_at,
            )
            db.add(np)
            db.flush()
            paper_id_map[p.id] = np.id
            if p.possible_duplicate_of is not None:
                dup_pairs.append((np, p.possible_duplicate_of))

            if p.pdf_path:
                from app.services.file_storage import drive_file_id
                if drive_file_id(p.pdf_path):
                    np.pdf_path = p.pdf_path
                    continue
                src_pdf = Path(p.pdf_path).resolve()
                data_root = settings.data_dir.resolve()
                if src_pdf.is_relative_to(data_root) and src_pdf.is_file():
                    if src_pdf.is_relative_to((data_root / "library" / "pdfs").resolve()):
                        np.pdf_path = str(src_pdf)
                    else:
                        clone_pdf_dir.mkdir(parents=True, exist_ok=True)
                        dest_pdf = clone_pdf_dir / f"{np.id}.pdf"
                        shutil.copy2(src_pdf, dest_pdf)
                        np.pdf_path = str(dest_pdf)

        for np, old_dup_id in dup_pairs:
            np.possible_duplicate_of = paper_id_map.get(old_dup_id)

        source_links = db.execute(
            select(ProjectPaperLink).where(ProjectPaperLink.project_id == src.id)
        ).scalars().all()
        for link in source_links:
            provenance = []
            for entry in link.provenance_json or []:
                copied = dict(entry)
                for key in ("review_paper_id", "migrated_from_paper_id", "merged_paper_id"):
                    if key in copied and copied[key] in paper_id_map:
                        copied[key] = paper_id_map[copied[key]]
                provenance.append(copied)
            if link.pdf_version_id:
                version = db.get(LibraryPdfVersion, link.pdf_version_id)
                if version is not None:
                    for entry in provenance:
                        cloned_id = entry.get("review_paper_id") or entry.get("migrated_from_paper_id")
                        if isinstance(cloned_id, int):
                            cloned_paper = db.get(Paper, cloned_id)
                            if cloned_paper is not None:
                                cloned_paper.pdf_path = version.file_path
                            break
            db.add(ProjectPaperLink(
                project_id=clone.id,
                library_record_id=link.library_record_id,
                screening_status=link.screening_status,
                screening_reason=link.screening_reason,
                extracted_json=dict(link.extracted_json) if link.extracted_json is not None else None,
                extraction_schema_hash=link.extraction_schema_hash,
                extraction_edited=link.extraction_edited,
                extraction_error=link.extraction_error,
                pdf_version_id=link.pdf_version_id,
                markdown_content=link.markdown_content,
                truncated_for_llm=link.truncated_for_llm,
                first_run_id=run_id_map.get(link.first_run_id) if link.first_run_id else None,
                deleted_at=link.deleted_at,
                source_origin=link.source_origin,
                provenance_json=provenance,
            ))

        src_sources = (
            db.execute(
                select(PaperSource)
                .join(Paper, Paper.id == PaperSource.paper_id)
                .where(Paper.project_id == src.id)
            )
            .scalars()
            .all()
        )
        for s in src_sources:
            new_pid = paper_id_map.get(s.paper_id)
            new_rid = run_id_map.get(s.run_id)
            if new_pid is not None and new_rid is not None:
                db.add(
                    PaperSource(
                        paper_id=new_pid,
                        source=s.source,
                        source_id=s.source_id,
                        run_id=new_rid,
                        raw=dict(s.raw) if s.raw else None,
                    )
                )

    db.commit()
    db.refresh(clone)
    return _to_detail(db, clone)


def delete_project(db: Session, settings: Settings, project_id: int) -> None:
    total = db.execute(select(func.count(Project.id))).scalar_one()
    if total <= 1:
        raise AppError(
            status_code=409,
            code="LAST_PROJECT_CANNOT_DELETE",
            message="Phải giữ lại tối thiểu 1 dự án trong hệ thống.",
        )
    proj = get_project_or_404(db, project_id)
    proj_dir = _safe_project_dir(settings.data_dir, project_id)
    db.delete(proj)
    db.commit()
    if proj_dir.exists():
        shutil.rmtree(proj_dir, ignore_errors=True)
