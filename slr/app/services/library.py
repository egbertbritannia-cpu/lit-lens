"""Library service for centralized paper management."""
from __future__ import annotations

import logging
from difflib import SequenceMatcher

from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from rapidfuzz import fuzz

from app.errors import AppError
from app.db import begin_sqlite_write
from app.models import (
    DuplicateResolution,
    LibraryPdfVersion,
    LibraryRecord,
    Paper,
    Project,
    ProjectPaperLink,
    utcnow,
)
from app.schemas import (
    AddToProjectResponse,
    AddToProjectItem,
    DuplicateSuspect,
    LibraryPdfVersionInfo,
    LibraryProjectUsage,
    LibraryRecordDetail,
    LibraryRecordSummary,
    PendingDuplicatePair,
    PendingDuplicateRecordSide,
    RestorableLinkInfo,
    UpdateLibraryRecordRequest,
)
from app.services.normalize import normalize_doi, normalize_title
from app.services.import_parser import validate_doi
from app.services.papers_compat import ensure_paper_for_link
from app.services.library_identity import doi_matches
from app.services.pdf_availability import pdf_is_available, session_data_dir
from app.services.duplicate_pairs import marked_duplicate_pairs

logger = logging.getLogger(__name__)


def _records_with_available_pdfs(db: Session, record_ids: list[int] | None = None) -> set[int]:
    if record_ids == []:
        return set()
    query = select(LibraryPdfVersion.library_record_id, LibraryPdfVersion.file_path)
    if record_ids is not None:
        query = query.where(LibraryPdfVersion.library_record_id.in_(record_ids))
    root = session_data_dir(db)
    return {int(record_id) for record_id, path in db.execute(query).all()
            if pdf_is_available(path, root)}


def _record_stats_maps(
    db: Session, record_ids: list[int]
) -> tuple[dict[int, int], dict[int, int]]:
    if not record_ids:
        return {}, {}

    pdf_rows = db.execute(
        select(
            LibraryPdfVersion.library_record_id,
            func.count(LibraryPdfVersion.id),
        )
        .where(LibraryPdfVersion.library_record_id.in_(record_ids))
        .group_by(LibraryPdfVersion.library_record_id)
    ).all()
    pdf_counts = {int(rid): int(cnt) for rid, cnt in pdf_rows}

    proj_rows = db.execute(
        select(
            ProjectPaperLink.library_record_id,
            func.count(ProjectPaperLink.id),
        )
        .where(
            ProjectPaperLink.library_record_id.in_(record_ids),
            ProjectPaperLink.deleted_at.is_(None),
        )
        .group_by(ProjectPaperLink.library_record_id)
    ).all()
    proj_counts = {int(rid): int(cnt) for rid, cnt in proj_rows}

    return pdf_counts, proj_counts


def to_record_summary(
    rec: LibraryRecord,
    *,
    pdf_version_count: int = 0,
    project_count: int = 0,
    has_available_pdf: bool = False,
) -> LibraryRecordSummary:
    return LibraryRecordSummary(
        id=rec.id,
        doi=rec.doi,
        title=rec.title,
        year=rec.year,
        authors=list(rec.authors or []),
        venue=rec.venue,
        citations=rec.citations,
        is_open_access=rec.is_open_access,
        created_at=rec.created_at,
        has_pdf=has_available_pdf,
        project_count=project_count,
        pdf_version_count=pdf_version_count,
    )


def get_library_record_or_404(db: Session, record_id: int) -> LibraryRecord:
    rec = db.get(LibraryRecord, record_id)
    if rec is None:
        raise AppError(
            status_code=404,
            code="LIBRARY_RECORD_NOT_FOUND",
            message=f"Không tìm thấy bản ghi thư viện #{record_id}.",
        )
    return rec


def search_library(
    db: Session,
    q: str | None = None,
    doi: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    min_citations: int | None = None,
    project_id: int | None = None,
    source_origin: str | None = None,
    has_pdf: bool | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[LibraryRecordSummary], int]:
    """Search library records with filters and return summaries with counts."""
    query = select(LibraryRecord)

    norm_doi = normalize_doi(doi)
    if doi and norm_doi:
        query = query.where(doi_matches(norm_doi))
    elif doi:
        query = query.where(LibraryRecord.doi == doi.strip().lower())

    if q and q.strip():
        raw_q = q.strip()
        norm_q = normalize_title(raw_q)
        author_values = func.json_each(LibraryRecord.authors).table_valued("value").alias("author_values")
        author_match = exists(select(1).select_from(author_values).where(
            author_values.c.value.ilike(f"%{raw_q}%")
        ))
        alias_values = func.json_each(LibraryRecord.alternate_dois).table_valued("value").alias("alias_values")
        alias_match = exists(select(1).select_from(alias_values).where(alias_values.c.value.ilike(f"%{raw_q}%")))
        if norm_q:
            query = query.where(
                or_(
                    LibraryRecord.title_norm.like(f"%{norm_q}%"),
                    LibraryRecord.title.ilike(f"%{raw_q}%"),
                    LibraryRecord.doi.ilike(f"%{raw_q}%"),
                    alias_match,
                    author_match,
                )
            )
        else:
            query = query.where(or_(LibraryRecord.title.ilike(f"%{raw_q}%"), author_match))

    if year_from is not None:
        query = query.where(LibraryRecord.year >= year_from)

    if year_to is not None:
        query = query.where(LibraryRecord.year <= year_to)

    if min_citations is not None:
        query = query.where(LibraryRecord.citations >= min_citations)

    if project_id is not None or source_origin is not None:
        conditions = [
            ProjectPaperLink.library_record_id == LibraryRecord.id,
            ProjectPaperLink.deleted_at.is_(None),
        ]
        if project_id is not None:
            conditions.append(ProjectPaperLink.project_id == project_id)
        if source_origin is not None:
            conditions.append(ProjectPaperLink.source_origin == source_origin)
        query = query.where(
            exists(
                select(ProjectPaperLink.id).where(*conditions)
            )
        )

    if has_pdf is not None:
        available_ids = _records_with_available_pdfs(db)
        condition = LibraryRecord.id.in_(available_ids)
        query = query.where(condition if has_pdf else ~condition)

    count_query = select(func.count()).select_from(query.subquery())
    total = int(db.execute(count_query).scalar_one())

    query = query.order_by(
        LibraryRecord.citations.desc(),
        LibraryRecord.year.desc().nullslast(),
        LibraryRecord.id.desc(),
    )
    query = query.offset((page - 1) * page_size).limit(page_size)

    records = list(db.execute(query).scalars().all())
    pdf_counts, proj_counts = _record_stats_maps(db, [r.id for r in records])
    available_ids = _records_with_available_pdfs(db, [r.id for r in records])

    items = [
        to_record_summary(
            rec,
            pdf_version_count=pdf_counts.get(rec.id, 0),
            project_count=proj_counts.get(rec.id, 0),
            has_available_pdf=rec.id in available_ids,
        )
        for rec in records
    ]
    return items, total


def get_library_record_detail(db: Session, record_id: int) -> LibraryRecordDetail:
    rec = (
        db.execute(
            select(LibraryRecord)
            .options(
                selectinload(LibraryRecord.pdf_versions),
                selectinload(LibraryRecord.project_links).selectinload(ProjectPaperLink.project),
            )
            .where(LibraryRecord.id == record_id)
        )
        .scalars()
        .first()
    )
    if rec is None:
        raise AppError(
            status_code=404,
            code="LIBRARY_RECORD_NOT_FOUND",
            message=f"Không tìm thấy bản ghi thư viện #{record_id}.",
        )

    pdf_versions = sorted(rec.pdf_versions, key=lambda v: v.version, reverse=True)
    active_links = [lnk for lnk in rec.project_links if lnk.deleted_at is None]

    return LibraryRecordDetail(
        id=rec.id,
        doi=rec.doi,
        title=rec.title,
        year=rec.year,
        authors=list(rec.authors or []),
        venue=rec.venue,
        citations=rec.citations,
        is_open_access=rec.is_open_access,
        created_at=rec.created_at,
        has_pdf=any(pdf_is_available(v.file_path, session_data_dir(db)) for v in pdf_versions),
        project_count=len(active_links),
        pdf_version_count=len(pdf_versions),
        abstract=rec.abstract,
        oa_url=rec.oa_url,
        alternate_dois=list(rec.alternate_dois or []),
        metadata_sources=dict(rec.metadata_sources or {}),
        updated_at=rec.updated_at,
        pdf_versions=[
            LibraryPdfVersionInfo(
                id=v.id,
                version=v.version,
                file_path=v.file_path,
                file_hash=v.file_hash,
                file_size_bytes=v.file_size_bytes,
                source_description=v.source_description,
                created_at=v.created_at,
            )
            for v in pdf_versions
        ],
        project_links=[
            LibraryProjectUsage(
                project_id=lnk.project_id,
                project_name=lnk.project.name if lnk.project else f"Project #{lnk.project_id}",
                screening_status=lnk.screening_status,
                screening_reason=lnk.screening_reason,
                extraction_schema_hash=lnk.extraction_schema_hash,
                has_extracted_json=lnk.extracted_json is not None,
                pdf_version_id=lnk.pdf_version_id,
                source_origin=lnk.source_origin,
                provenance=list(lnk.provenance_json or []),
                extracted_json=lnk.extracted_json,
                deleted_at=lnk.deleted_at,
                updated_at=lnk.updated_at,
            )
            for lnk in sorted(rec.project_links, key=lambda item: item.project_id)
        ],
    )


def update_library_record(
    db: Session,
    record_id: int,
    body: UpdateLibraryRecordRequest,
) -> LibraryRecordDetail:
    begin_sqlite_write(db)
    rec = get_library_record_or_404(db, record_id)

    if body.title is not None:
        cleaned_title = body.title.strip()
        if not cleaned_title:
            raise AppError(422, "INVALID_TITLE", "Tiêu đề không được để trống.")
        rec.title = cleaned_title
        rec.title_norm = normalize_title(cleaned_title)

    if "doi" in body.model_fields_set:
        norm_doi = normalize_doi(body.doi)
        if norm_doi is not None and not validate_doi(norm_doi):
            raise AppError(422, "INVALID_DOI", "DOI không đúng định dạng.")
        if norm_doi is not None and norm_doi != rec.doi:
            conflict = db.execute(
                select(LibraryRecord).where(
                    doi_matches(norm_doi),
                    LibraryRecord.id != rec.id,
                )
            ).scalar_one_or_none()
            if conflict is not None:
                raise AppError(
                    status_code=409,
                    code="DUPLICATE_DOI",
                    message=f"DOI '{norm_doi}' đã tồn tại ở bản ghi #{conflict.id}.",
                    details={"existing_record_id": conflict.id},
                )
        rec.doi = norm_doi

    if "year" in body.model_fields_set:
        rec.year = body.year
    if "authors" in body.model_fields_set and body.authors is not None:
        rec.authors = [a.strip() for a in body.authors if a.strip()]
    if "venue" in body.model_fields_set:
        rec.venue = body.venue.strip() if body.venue else None
    if "abstract" in body.model_fields_set:
        rec.abstract = body.abstract.strip() if body.abstract else None

    links = db.execute(select(ProjectPaperLink).where(
        ProjectPaperLink.library_record_id == record_id
    )).scalars().all()
    for link in links:
        paper = ensure_paper_for_link(db, link, rec)
        if rec.doi:
            conflicting_paper = db.execute(select(Paper.id).where(
                Paper.project_id == link.project_id, Paper.doi == rec.doi, Paper.id != paper.id
            )).scalar_one_or_none()
            if conflicting_paper is not None:
                raise AppError(409, "DUPLICATE_PROJECT_DOI", "DOI đã tồn tại trong dự án liên quan.")
        paper.title = rec.title
        paper.title_norm = rec.title_norm
        paper.doi = rec.doi
        paper.year = rec.year
        paper.authors = list(rec.authors or [])
        paper.venue = rec.venue
        paper.abstract = rec.abstract

    rec.updated_at = utcnow()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        conflict = db.execute(select(LibraryRecord).where(
            doi_matches(norm_doi), LibraryRecord.id != record_id
        )).scalar_one_or_none() if "doi" in body.model_fields_set and norm_doi else None
        if conflict is None:
            raise
        raise AppError(409, "DUPLICATE_DOI", f"DOI '{norm_doi}' đã tồn tại ở bản ghi #{conflict.id}.",
                       details={"existing_record_id": conflict.id})
    return get_library_record_detail(db, record_id)


def _latest_pdf_version_id(db: Session, record_id: int) -> int | None:
    versions = db.execute(
        select(LibraryPdfVersion)
        .where(LibraryPdfVersion.library_record_id == record_id)
        .order_by(LibraryPdfVersion.version.desc())
    ).scalars().all()
    root = session_data_dir(db)
    return next((version.id for version in versions if pdf_is_available(version.file_path, root)), None)


def add_to_project(
    db: Session,
    project_id: int,
    library_record_ids: list[int],
    *,
    restore_deleted: bool = False,
) -> AddToProjectResponse:
    """Add library records to a project safely with savepoint concurrency & soft-delete restore."""
    begin_sqlite_write(db)
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(
            status_code=404,
            code="PROJECT_NOT_FOUND",
            message=f"Không tìm thấy dự án #{project_id}.",
        )

    if not library_record_ids:
        return AddToProjectResponse(added_count=0, skipped_count=0)

    # Validate all requested records exist
    unique_ids = list(dict.fromkeys(library_record_ids))
    records = (
        db.execute(select(LibraryRecord).where(LibraryRecord.id.in_(unique_ids)))
        .scalars()
        .all()
    )
    record_map = {r.id: r for r in records}
    added = 0
    skipped = 0
    restored = 0
    restorable_items: list[RestorableLinkInfo] = []
    results: list[AddToProjectItem] = []
    now = utcnow()

    for record_id in library_record_ids:
        rec = record_map.get(record_id)
        if rec is None:
            skipped += 1
            results.append(AddToProjectItem(library_record_id=record_id, status="error", message="Không tìm thấy paper trong thư viện."))
            continue
        existing_link = db.execute(
            select(ProjectPaperLink).where(
                ProjectPaperLink.project_id == project_id,
                ProjectPaperLink.library_record_id == record_id,
            )
        ).scalar_one_or_none()

        if existing_link is not None:
            if existing_link.deleted_at is not None:
                if restore_deleted:
                    existing_link.deleted_at = None
                    existing_link.updated_at = now
                    if existing_link.pdf_version_id is None:
                        existing_link.pdf_version_id = _latest_pdf_version_id(db, record_id)
                    prov = list(existing_link.provenance_json or [])
                    prov.append({"origin": "library", "restored_at": now.isoformat()})
                    existing_link.provenance_json = prov
                    paper = ensure_paper_for_link(db, existing_link, rec)
                    paper.deleted_at = None
                    if existing_link.pdf_version_id is not None:
                        version = db.get(LibraryPdfVersion, existing_link.pdf_version_id)
                        if version is not None:
                            paper.pdf_path = version.file_path
                            if paper.status == "metadata_only":
                                paper.status = "manual_uploaded"
                    restored += 1
                    added += 1
                    results.append(AddToProjectItem(library_record_id=record_id, title=rec.title, status="restored"))
                else:
                    restorable_items.append(
                        RestorableLinkInfo(
                            library_record_id=record_id,
                            title=rec.title,
                            prior_screening_status=existing_link.screening_status,
                            prior_screening_reason=existing_link.screening_reason,
                            deleted_at=existing_link.deleted_at,
                        )
                    )
                    skipped += 1
                    results.append(AddToProjectItem(library_record_id=record_id, title=rec.title, status="restore_required", message="Bài đã được gỡ khỏi dự án."))
            else:
                ensure_paper_for_link(db, existing_link, rec)
                prov = list(existing_link.provenance_json or [])
                if not any(entry.get("origin") == "library" for entry in prov):
                    prov.append({"origin": "library", "encountered_at": now.isoformat()})
                    existing_link.provenance_json = prov
                skipped += 1
                results.append(AddToProjectItem(library_record_id=record_id, title=rec.title, status="already_present"))
            continue

        latest_pdf_id = _latest_pdf_version_id(db, record_id)
        try:
            with db.begin_nested():
                link = ProjectPaperLink(
                    project_id=project_id,
                    library_record_id=record_id,
                    screening_status="pending",
                    pdf_version_id=latest_pdf_id,
                    source_origin="library",
                    provenance_json=[{"origin": "library", "added_at": now.isoformat()}],
                )
                db.add(link)
                db.flush()
                ensure_paper_for_link(db, link, rec)
            added += 1
            results.append(AddToProjectItem(library_record_id=record_id, title=rec.title, status="added"))
        except IntegrityError:
            concurrent_link = db.execute(select(ProjectPaperLink.id).where(
                ProjectPaperLink.project_id == project_id,
                ProjectPaperLink.library_record_id == record_id,
            )).scalar_one_or_none()
            if concurrent_link is None:
                raise
            skipped += 1
            results.append(AddToProjectItem(library_record_id=record_id, title=rec.title, status="already_present"))

    project.updated_at = now
    db.commit()
    return AddToProjectResponse(
        added_count=added,
        skipped_count=skipped,
        restored_count=restored,
        restorable_items=restorable_items,
        results=results,
    )


def merge_records(
    db: Session,
    target_id: int,
    source_id: int,
) -> LibraryRecordSummary:
    """Merge two library records, combining metadata, PDF versions, and project links."""
    begin_sqlite_write(db)
    if target_id == source_id:
        raise AppError(
            status_code=422,
            code="INVALID_MERGE",
            message="Không thể gộp một bản ghi với chính nó.",
        )

    target = get_library_record_or_404(db, target_id)
    source = get_library_record_or_404(db, source_id)

    # Merge DOI & alternate_dois
    source_doi = source.doi
    if not target.doi and source_doi:
        # Release the unique DOI before assigning it to the surviving record.
        source.doi = None
        db.flush()
        target.doi = source_doi

    alt_dois = list(target.alternate_dois or [])
    for candidate_doi in [source_doi, *(source.alternate_dois or [])]:
        if candidate_doi and candidate_doi != target.doi and candidate_doi not in alt_dois:
            alt_dois.append(candidate_doi)
    target.alternate_dois = alt_dois

    if source.citations > target.citations:
        target.citations = source.citations
    if target.year is None and source.year is not None:
        target.year = source.year
    if not target.venue and source.venue:
        target.venue = source.venue
    if source.abstract and (not target.abstract or len(source.abstract) > len(target.abstract)):
        target.abstract = source.abstract
    if source.is_open_access and not target.is_open_access:
        target.is_open_access = True
    if not target.oa_url and source.oa_url:
        target.oa_url = source.oa_url

    # Union authors preserving order
    merged_authors = list(target.authors or [])
    seen_authors = set(merged_authors)
    for author in source.authors or []:
        if author not in seen_authors:
            seen_authors.add(author)
            merged_authors.append(author)
    target.authors = merged_authors

    # Merge metadata_sources
    merged_sources = dict(target.metadata_sources or {})
    snapshots = list(merged_sources.get("merged_metadata") or [])
    snapshots.append({"record_id": source.id, "doi": source_doi, "title": source.title,
                      "year": source.year, "authors": list(source.authors or []),
                      "venue": source.venue, "abstract": source.abstract,
                      "citations": source.citations, "is_open_access": source.is_open_access,
                      "oa_url": source.oa_url})
    merged_sources["merged_metadata"] = snapshots
    for key, val in (source.metadata_sources or {}).items():
        if key not in merged_sources:
            merged_sources[key] = val
        elif isinstance(val, list) and isinstance(merged_sources[key], list):
            merged_sources[key] = [*merged_sources[key], *val]
        elif key == "extra_columns" and isinstance(val, dict) and isinstance(merged_sources[key], dict):
            merged_sources.setdefault("merged_extra_columns", []).append(val)
    merged_sources.setdefault("merged_from_ids", [])
    if isinstance(merged_sources["merged_from_ids"], list) and source_id not in merged_sources["merged_from_ids"]:
        merged_sources["merged_from_ids"].append(source_id)
    target.metadata_sources = merged_sources

    # Move & deduplicate LibraryPdfVersion rows from source to target
    target_versions = (
        db.execute(
            select(LibraryPdfVersion).where(LibraryPdfVersion.library_record_id == target_id)
        )
        .scalars()
        .all()
    )
    target_by_hash = {v.file_hash: v for v in target_versions}
    next_version = max((v.version for v in target_versions), default=0) + 1

    source_versions = (
        db.execute(
            select(LibraryPdfVersion)
            .where(LibraryPdfVersion.library_record_id == source_id)
            .order_by(LibraryPdfVersion.version.asc())
        )
        .scalars()
        .all()
    )
    version_remap: dict[int, int] = {}
    for sv in source_versions:
        if sv.file_hash in target_by_hash:
            version_remap[sv.id] = target_by_hash[sv.file_hash].id
        else:
            sv.library_record_id = target_id
            sv.version = next_version
            next_version += 1
            target_by_hash[sv.file_hash] = sv
    db.flush()

    # Re-point ProjectPaperLink rows
    source_links = (
        db.execute(
            select(ProjectPaperLink).where(ProjectPaperLink.library_record_id == source_id)
        )
        .scalars()
        .all()
    )
    for link in source_links:
        if link.pdf_version_id in version_remap:
            link.pdf_version_id = version_remap[link.pdf_version_id]

        existing_target_link = db.execute(
            select(ProjectPaperLink).where(
                ProjectPaperLink.project_id == link.project_id,
                ProjectPaperLink.library_record_id == target_id,
            )
        ).scalar_one_or_none()

        if existing_target_link is not None:
            target_paper = ensure_paper_for_link(db, existing_target_link, target)
            source_paper = ensure_paper_for_link(db, link, source)
            if existing_target_link.deleted_at is not None and link.deleted_at is None:
                existing_target_link.deleted_at = None
                target_paper.deleted_at = None
            if link.extracted_json and not existing_target_link.extracted_json:
                existing_target_link.extracted_json = link.extracted_json
                existing_target_link.extraction_schema_hash = link.extraction_schema_hash
                existing_target_link.extraction_edited = link.extraction_edited
                target_paper.extracted_json = link.extracted_json
                target_paper.extraction_schema_hash = link.extraction_schema_hash
                target_paper.extraction_edited = link.extraction_edited
                target_paper.status = "extracted"
            if link.markdown_content and not existing_target_link.markdown_content:
                existing_target_link.markdown_content = link.markdown_content
                target_paper.markdown_content = link.markdown_content
            if link.pdf_version_id and not existing_target_link.pdf_version_id:
                existing_target_link.pdf_version_id = link.pdf_version_id
                version = db.get(LibraryPdfVersion, link.pdf_version_id)
                if version is not None:
                    target_paper.pdf_path = version.file_path
                    if target_paper.status == "metadata_only":
                        target_paper.status = "manual_uploaded"
            prov = list(existing_target_link.provenance_json or [])
            for item in link.provenance_json or []:
                if not (item.get("review_paper_id") or item.get("migrated_from_paper_id")) and item not in prov:
                    prov.append(item)
            if source_paper.id != target_paper.id:
                original_deleted_at = source_paper.deleted_at or link.deleted_at
                if link.pdf_version_id:
                    source_version = db.get(LibraryPdfVersion, link.pdf_version_id)
                    if source_version is not None:
                        source_paper.pdf_path = source_version.file_path
                prov.append({
                    "merged_paper_id": source_paper.id,
                    "screening_status": source_paper.screening_status,
                    "screening_reason": source_paper.screening_reason,
                    "extracted_json": link.extracted_json,
                    "extraction_schema_hash": link.extraction_schema_hash,
                    "extraction_edited": link.extraction_edited,
                    "extraction_error": link.extraction_error,
                    "markdown_content": link.markdown_content,
                    "pdf_version_id": link.pdf_version_id,
                    "deleted_at": original_deleted_at.isoformat() if original_deleted_at else None,
                })
                source_paper.deleted_at = utcnow()
            existing_target_link.provenance_json = prov
            db.delete(link)
        else:
            link.library_record_id = target_id

    # Delete duplicate PDF versions that were remapped
    for old_vid in version_remap:
        old_ver = db.get(LibraryPdfVersion, old_vid)
        if old_ver is not None and old_ver.library_record_id == source_id:
            db.delete(old_ver)

    # Carry decisions about other records to the surviving identity.
    resolutions = (
        db.execute(
            select(DuplicateResolution).where(
                or_(
                    DuplicateResolution.record_a_id == source_id,
                    DuplicateResolution.record_b_id == source_id,
                )
            )
        )
        .scalars()
        .all()
    )
    for res in resolutions:
        other_id = res.record_b_id if res.record_a_id == source_id else res.record_a_id
        if other_id == target_id:
            db.delete(res)
            continue
        a, b = min(target_id, other_id), max(target_id, other_id)
        already_exists = db.execute(select(DuplicateResolution.id).where(
            DuplicateResolution.record_a_id == a, DuplicateResolution.record_b_id == b
        )).scalar_one_or_none()
        if already_exists is not None:
            db.delete(res)
        else:
            res.record_a_id, res.record_b_id = a, b

    db.flush()
    db.delete(source)
    db.commit()
    db.refresh(target)

    pdf_counts, proj_counts = _record_stats_maps(db, [target.id])
    return to_record_summary(
        target,
        pdf_version_count=pdf_counts.get(target.id, 0),
        project_count=proj_counts.get(target.id, 0),
        has_available_pdf=target.id in _records_with_available_pdfs(db, [target.id]),
    )


def _dismissed_pair_set(db: Session) -> set[tuple[int, int]]:
    rows = db.execute(
        select(DuplicateResolution.record_a_id, DuplicateResolution.record_b_id).where(
            DuplicateResolution.decision == "separate"
        )
    ).all()
    return {(min(int(a), int(b)), max(int(a), int(b))) for a, b in rows}


def _compute_pair_similarity(rec_a: LibraryRecord, rec_b: LibraryRecord) -> float:
    if rec_a.doi and rec_b.doi and rec_a.doi == rec_b.doi:
        return 1.0
    similarity = SequenceMatcher(None, rec_a.title_norm, rec_b.title_norm).ratio()
    if rec_a.year and rec_b.year and rec_a.year == rec_b.year:
        similarity *= 1.1
    return min(similarity, 1.0)


def find_duplicate_suspects(
    db: Session,
    record_id: int,
    threshold: float = 0.75,
) -> list[DuplicateSuspect]:
    """Find potential duplicate records based on title similarity, excluding dismissed pairs."""
    record = get_library_record_or_404(db, record_id)
    dismissed = _dismissed_pair_set(db)

    candidates = (
        db.execute(select(LibraryRecord).where(LibraryRecord.id != record_id))
        .scalars()
        .all()
    )

    suspects: list[DuplicateSuspect] = []
    for candidate in candidates:
        pair = (min(record.id, candidate.id), max(record.id, candidate.id))
        if pair in dismissed:
            continue
        score = _compute_pair_similarity(record, candidate)
        if score >= threshold:
            suspects.append(
                DuplicateSuspect(
                    id=candidate.id,
                    doi=candidate.doi,
                    title=candidate.title,
                    year=candidate.year,
                    authors=list(candidate.authors or []),
                    venue=candidate.venue,
                    metadata_sources=dict(candidate.metadata_sources or {}),
                    similarity_score=round(score, 4),
                )
            )

    suspects.sort(key=lambda s: s.similarity_score, reverse=True)
    return suspects


def dismiss_duplicate_pair(
    db: Session,
    record_a_id: int,
    record_b_id: int,
) -> DuplicateResolution:
    if record_a_id == record_b_id:
        raise AppError(422, "INVALID_PAIR", "Hai bản ghi phải khác nhau.")
    get_library_record_or_404(db, record_a_id)
    get_library_record_or_404(db, record_b_id)

    a, b = min(record_a_id, record_b_id), max(record_a_id, record_b_id)
    existing = db.execute(
        select(DuplicateResolution).where(
            DuplicateResolution.record_a_id == a,
            DuplicateResolution.record_b_id == b,
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.decision = "separate"
        db.commit()
        db.refresh(existing)
        return existing

    res = DuplicateResolution(record_a_id=a, record_b_id=b, decision="separate")
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


def list_pending_duplicates(
    db: Session,
    *,
    project_id: int | None = None,
    threshold: float = 0.75,
) -> list[PendingDuplicatePair]:
    if project_id is not None:
        if db.get(Project, project_id) is None:
            raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")
        records = (
            db.execute(
                select(LibraryRecord)
                .join(
                    ProjectPaperLink,
                    ProjectPaperLink.library_record_id == LibraryRecord.id,
                )
                .where(
                    ProjectPaperLink.project_id == project_id,
                    ProjectPaperLink.deleted_at.is_(None),
                )
                .order_by(LibraryRecord.id.asc())
            )
            .scalars()
            .all()
        )
    else:
        records = (
            db.execute(select(LibraryRecord).order_by(LibraryRecord.id.asc()))
            .scalars()
            .all()
        )

    dismissed = _dismissed_pair_set(db)
    pairs: list[PendingDuplicatePair] = []

    from app.services.dashboard import _candidate_pairs_from_library_records, _LibRecLite

    lightweight = [_LibRecLite(id=r.id, doi=r.doi, title_norm=r.title_norm, year=r.year) for r in records]
    candidates = _candidate_pairs_from_library_records(lightweight) if threshold >= 0.75 else [
        (i, j) for i in range(len(records)) for j in range(i + 1, len(records))
    ]
    marked, _ = marked_duplicate_pairs(db, project_id)
    indices = {record.id: index for index, record in enumerate(records)}
    candidate_set = set(candidates)
    for a, b in marked:
        if a in indices and b in indices:
            candidate_set.add((min(indices[a], indices[b]), max(indices[a], indices[b])))
    for i, j in sorted(candidate_set):
        rec_a, rec_b = records[i], records[j]
        pair_key = (min(rec_a.id, rec_b.id), max(rec_a.id, rec_b.id))
        if pair_key in dismissed:
            continue
        flagged = pair_key in marked and threshold == 0.75
        if not flagged and threshold >= 0.75 and not (rec_a.doi and rec_a.doi == rec_b.doi):
            la, lb = len(rec_a.title_norm), len(rec_b.title_norm)
            if not la or not lb or (2.0 * min(la, lb) / (la + lb)) < (0.75 / 1.1):
                continue
            if fuzz.ratio(rec_a.title_norm, rec_b.title_norm) < 67.5:
                continue
        score = _compute_pair_similarity(rec_a, rec_b)
        if flagged or score >= threshold:
            pairs.append(PendingDuplicatePair(
                record_a=PendingDuplicateRecordSide(
                    id=rec_a.id, doi=rec_a.doi, title=rec_a.title, year=rec_a.year,
                    authors=list(rec_a.authors or []), venue=rec_a.venue,
                    metadata_sources=dict(rec_a.metadata_sources or {}),
                ),
                record_b=PendingDuplicateRecordSide(
                    id=rec_b.id, doi=rec_b.doi, title=rec_b.title, year=rec_b.year,
                    authors=list(rec_b.authors or []), venue=rec_b.venue,
                    metadata_sources=dict(rec_b.metadata_sources or {}),
                ),
                similarity_score=round(score, 4),
            ))

    pairs.sort(key=lambda p: p.similarity_score, reverse=True)
    return pairs
