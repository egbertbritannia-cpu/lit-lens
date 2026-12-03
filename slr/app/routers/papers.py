from __future__ import annotations

import math
from typing import Literal, cast

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.errors import AppError
from app.models import Paper, PaperSource, Project, utcnow
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import (
    BulkScreeningRequest,
    BulkScreeningResponse,
    PaginatedPapersResponse,
    PaperDetail,
    PaperSourceInfo,
    PaperStatus,
    PaperSummary,
    ScreeningStatus,
    ScreeningUpdateRequest,
)
from app.services.export import build_papers_csv
from app.services.papers_compat import find_link_for_paper, merged_paper_history, register_search_paper, sync_pdf_to_library, sync_screening_to_link
from app.services.pdf_availability import pdf_is_available, session_data_dir
from app.services.duplicate_pairs import marked_duplicate_pairs

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/papers",
    tags=["papers"],
    responses=COMMON_ERROR_RESPONSES,
)


@router.post("/{paper_id}/prepare-duplicate", response_model=dict[str, bool])
def prepare_legacy_duplicate(
    project_id: int, paper_id: int, request: Request, db: Session = Depends(get_db)
) -> dict[str, bool]:
    """Make an old flagged pair available in the library comparison screen."""
    project = _ensure_project(db, project_id)
    paper = _get_active_paper_or_404(db, project_id, paper_id)
    if paper.possible_duplicate_of is None:
        raise AppError(409, "DUPLICATE_FLAG_MISSING", "Bài này không còn được đánh dấu nghi trùng.")
    other = _get_active_paper_or_404(db, project_id, paper.possible_duplicate_of)
    for item in (paper, other):
        register_search_paper(db, item)
        sync_screening_to_link(db, item)
        if pdf_is_available(item.pdf_path, request.app.state.settings.data_dir):
            sync_pdf_to_library(db, item, request.app.state.settings.data_dir)
    first = find_link_for_paper(db, paper)
    second = find_link_for_paper(db, other)
    if first is None or second is None or first.library_record_id == second.library_record_id:
        raise AppError(409, "DUPLICATE_IDENTITY_COLLISION", "Không thể tạo hai hồ sơ riêng cho cặp này; cần đối soát dữ liệu cũ.")
    project.updated_at = utcnow()
    db.commit()
    return {"prepared": True}


def _ensure_project(db: Session, project_id: int) -> Project:
    proj = db.get(Project, project_id)
    if proj is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")
    return proj


def _get_active_paper_or_404(
    db: Session, project_id: int, paper_id: int, *, include_deleted: bool = False
) -> Paper:
    _ensure_project(db, project_id)
    stmt = (
        select(Paper)
        .options(selectinload(Paper.sources))
        .where(Paper.id == paper_id, Paper.project_id == project_id)
    )
    if not include_deleted:
        stmt = stmt.where(Paper.deleted_at.is_(None))
    paper = db.execute(stmt).scalar_one_or_none()
    if paper is None:
        raise AppError(404, "PAPER_NOT_FOUND", f"Không tìm thấy bài báo #{paper_id}.")
    return paper


def paper_to_summary(paper: Paper) -> PaperSummary:
    src_names = sorted({s.source for s in paper.sources})
    return PaperSummary(
        id=paper.id,
        project_id=paper.project_id,
        doi=paper.doi,
        title=paper.title,
        year=paper.year,
        authors=list(paper.authors),
        venue=paper.venue,
        abstract=paper.abstract,
        citations=paper.citations,
        is_open_access=paper.is_open_access,
        oa_url=paper.oa_url,
        screening_status=cast(ScreeningStatus, paper.screening_status),
        screening_reason=paper.screening_reason,
        status=cast(PaperStatus, paper.status),
        possible_duplicate_of=paper.possible_duplicate_of,
        duplicate_similarity=paper.duplicate_similarity,
        pdf_path=paper.pdf_path,
        pdf_error=paper.pdf_error,
        extraction_schema_hash=paper.extraction_schema_hash,
        extraction_edited=paper.extraction_edited,
        extraction_error=paper.extraction_error,
        truncated_for_llm=paper.truncated_for_llm,
        sources=src_names,
        created_at=paper.created_at,
        updated_at=paper.updated_at,
    )


def paper_to_detail(paper: Paper) -> PaperDetail:
    summary = paper_to_summary(paper)
    source_records = [
        PaperSourceInfo(source=s.source, source_id=s.source_id, run_id=s.run_id)
        for s in paper.sources
    ]
    return PaperDetail(
        **summary.model_dump(),
        markdown_content=paper.markdown_content,
        extracted_json=dict(paper.extracted_json) if paper.extracted_json else None,
        source_records=source_records,
    )


@router.get("", response_model=PaginatedPapersResponse)
def list_papers(
    project_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: Literal["citations", "year", "title", "created_at"] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    search: str | None = None,
    source: Literal["openalex", "semantic_scholar"] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    only_open_access: bool | None = None,
    possible_duplicate_only: bool = False,
    screening_status: ScreeningStatus | None = None,
    status: PaperStatus | None = None,
    work_filter: Literal["missing_pdf", "extracted", "stale_schema", "legacy_duplicates"] | None = None,
    db: Session = Depends(get_db),
) -> PaginatedPapersResponse:
    project = _ensure_project(db, project_id)
    base_cond = (Paper.project_id == project_id) & (Paper.deleted_at.is_(None))
    stmt = select(Paper).options(selectinload(Paper.sources)).where(base_cond)
    included_paths = db.execute(select(Paper.id, Paper.pdf_path).where(
        base_cond, Paper.screening_status == "include"
    )).all()
    data_dir = session_data_dir(db)
    missing_pdf_ids = [paper_id for paper_id, path in included_paths if not pdf_is_available(path, data_dir)]

    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Paper.title.ilike(q),
                Paper.doi.ilike(q),
                Paper.abstract.ilike(q),
            )
        )
    if source is not None:
        stmt = stmt.where(
            Paper.sources.any(PaperSource.source == source)
        )
    if year_from is not None:
        stmt = stmt.where(Paper.year >= year_from)
    if year_to is not None:
        stmt = stmt.where(Paper.year <= year_to)
    if only_open_access is True:
        stmt = stmt.where(Paper.is_open_access.is_(True))
    elif only_open_access is False:
        stmt = stmt.where(Paper.is_open_access.is_(False))
    if possible_duplicate_only:
        stmt = stmt.where(Paper.possible_duplicate_of.is_not(None))
    if screening_status is not None:
        stmt = stmt.where(Paper.screening_status == screening_status)
    if status is not None:
        stmt = stmt.where(Paper.status == status)
    if work_filter == "missing_pdf":
        stmt = stmt.where(Paper.screening_status == "include", Paper.id.in_(missing_pdf_ids))
    elif work_filter == "extracted":
        stmt = stmt.where(Paper.screening_status == "include", Paper.extracted_json.is_not(None))
    elif work_filter == "stale_schema":
        stmt = stmt.where(
            Paper.screening_status == "include", Paper.extracted_json.is_not(None),
            or_(Paper.extraction_schema_hash.is_(None), Paper.extraction_schema_hash != project.extraction_schema_hash),
        )
    elif work_filter == "legacy_duplicates":
        _, pairs = marked_duplicate_pairs(db, project_id)
        flagged_rows = db.execute(select(Paper.id, Paper.possible_duplicate_of).where(
            base_cond, Paper.possible_duplicate_of.is_not(None)
        )).all()
        representatives: dict[tuple[int, int], int] = {}
        for paper_id, target_id in flagged_rows:
            if target_id is None:
                continue
            pair = (min(paper_id, target_id), max(paper_id, target_id))
            if pair in pairs:
                representatives[pair] = min(paper_id, representatives.get(pair, paper_id))
        stmt = stmt.where(Paper.id.in_(list(representatives.values())))

    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int(db.execute(count_stmt).scalar_one())

    sort_col_map = {
        "citations": Paper.citations,
        "year": Paper.year,
        "title": Paper.title,
        "created_at": Paper.created_at,
    }
    col = sort_col_map[sort_by]
    order_expr = asc(col) if sort_dir == "asc" else desc(col)

    offset = (page - 1) * page_size
    rows = (
        db.execute(stmt.order_by(order_expr, Paper.id.desc()).offset(offset).limit(page_size))
        .scalars()
        .all()
    )

    included_count = int(
        db.execute(
            select(func.count(Paper.id)).where(base_cond & (Paper.screening_status == "include"))
        ).scalar_one()
    )
    excluded_count = int(
        db.execute(
            select(func.count(Paper.id)).where(base_cond & (Paper.screening_status == "exclude"))
        ).scalar_one()
    )
    pending_count = int(
        db.execute(
            select(func.count(Paper.id)).where(base_cond & (Paper.screening_status == "pending"))
        ).scalar_one()
    )
    pdf_count = len(included_paths) - len(missing_pdf_ids)
    extracted_count = int(
        db.execute(
            select(func.count(Paper.id)).where(
                base_cond
                & (Paper.screening_status == "include")
                & (Paper.status == "extracted")
            )
        ).scalar_one()
    )

    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedPapersResponse(
        items=[paper_to_summary(p) for p in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        included_count=included_count,
        excluded_count=excluded_count,
        pending_count=pending_count,
        pdf_count=pdf_count,
        extracted_count=extracted_count,
    )


@router.get("/export.csv")
def export_papers_csv(
    project_id: int,
    screening_status: ScreeningStatus | None = None,
    db: Session = Depends(get_db),
) -> Response:
    _ensure_project(db, project_id)
    stmt = (
        select(Paper)
        .options(selectinload(Paper.sources))
        .where(Paper.project_id == project_id, Paper.deleted_at.is_(None))
        .order_by(Paper.id.asc())
    )
    if screening_status is not None:
        stmt = stmt.where(Paper.screening_status == screening_status)
    papers = db.execute(stmt).scalars().all()
    sources_map = {p.id: sorted({s.source for s in p.sources}) for p in papers}
    csv_bytes = build_papers_csv(papers, sources_map)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="litlens_papers_p{project_id}.csv"'
        },
    )


@router.get("/{paper_id}", response_model=PaperDetail)
def get_paper(
    project_id: int, paper_id: int, db: Session = Depends(get_db)
) -> PaperDetail:
    paper = _get_active_paper_or_404(db, project_id, paper_id, include_deleted=True)
    if paper.deleted_at is not None:
        history = merged_paper_history(db, project_id, paper_id, active_only=True)
        if history is None or history.get("deleted_at") is not None:
            raise AppError(404, "PAPER_NOT_FOUND", f"Không tìm thấy bài báo #{paper_id}.")
    return paper_to_detail(paper)


@router.patch("/{paper_id}/screening", response_model=PaperSummary)
def update_screening(
    project_id: int,
    paper_id: int,
    body: ScreeningUpdateRequest,
    db: Session = Depends(get_db),
) -> PaperSummary:
    paper = _get_active_paper_or_404(db, project_id, paper_id)
    paper.screening_status = body.screening_status
    paper.screening_reason = (
        body.screening_reason.strip() if body.screening_reason else None
    )
    sync_screening_to_link(db, paper)
    db.commit()
    db.refresh(paper)
    return paper_to_summary(paper)


@router.post("/bulk-screening", response_model=BulkScreeningResponse)
def bulk_screening(
    project_id: int,
    body: BulkScreeningRequest,
    db: Session = Depends(get_db),
) -> BulkScreeningResponse:
    _ensure_project(db, project_id)
    papers = (
        db.execute(
            select(Paper).where(
                Paper.project_id == project_id,
                Paper.deleted_at.is_(None),
                Paper.id.in_(body.paper_ids),
            )
        )
        .scalars()
        .all()
    )
    reason = body.screening_reason.strip() if body.screening_reason else None
    for p in papers:
        p.screening_status = body.screening_status
        p.screening_reason = reason
        sync_screening_to_link(db, p)
    db.commit()
    return BulkScreeningResponse(updated_count=len(papers))


@router.delete("/{paper_id}", response_model=PaperSummary)
def soft_delete_paper(
    project_id: int, paper_id: int, db: Session = Depends(get_db)
) -> PaperSummary:
    paper = _get_active_paper_or_404(db, project_id, paper_id)
    paper.deleted_at = utcnow()
    sync_screening_to_link(db, paper)
    db.commit()
    db.refresh(paper)
    return paper_to_summary(paper)


@router.post("/{paper_id}/restore", response_model=PaperSummary)
def restore_paper(
    project_id: int, paper_id: int, db: Session = Depends(get_db)
) -> PaperSummary:
    paper = _get_active_paper_or_404(db, project_id, paper_id, include_deleted=True)
    if merged_paper_history(db, project_id, paper_id) is not None:
        raise AppError(409, "MERGED_PAPER_HISTORY", "Bài này là lịch sử của một hồ sơ đã gộp; hãy khôi phục hồ sơ hiện tại.")
    paper.deleted_at = None
    sync_screening_to_link(db, paper)
    db.commit()
    db.refresh(paper)
    return paper_to_summary(paper)
