from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Paper, Project, ProjectPaperLink, SearchRun
from app.schemas import (
    PrismaExtraction,
    PrismaIdentification,
    PrismaRetrieval,
    PrismaScreening,
    PrismaStats,
)


def compute_prisma_stats(db: Session, project_id: int) -> PrismaStats:
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")

    runs = (
        db.execute(
            select(SearchRun).where(
                SearchRun.project_id == project_id,
                SearchRun.status.in_(["done", "partial"]),
            )
        )
        .scalars()
        .all()
    )

    total_identified = 0
    duplicates_removed = 0
    existing_skipped = 0
    by_source: dict[str, int] = {}

    for r in runs:
        total_identified += r.n_identified_total
        duplicates_removed += r.n_duplicates
        existing_skipped += r.n_existing_skipped
        for src, cnt in (r.n_by_source or {}).items():
            by_source[src] = by_source.get(src, 0) + int(cnt)

    imported_links = db.execute(
        select(ProjectPaperLink).where(
            ProjectPaperLink.project_id == project_id,
            ProjectPaperLink.source_origin.in_(["library", "import"]),
            ProjectPaperLink.deleted_at.is_(None),
        )
    ).scalars().all()
    for link in imported_links:
        source = "library" if link.source_origin == "library" else "import"
        by_source[source] = by_source.get(source, 0) + 1
        total_identified += 1

    papers = (
        db.execute(
            select(Paper).where(
                Paper.project_id == project_id,
                Paper.deleted_at.is_(None),
            )
        )
        .scalars()
        .all()
    )

    pending = 0
    excluded = 0
    included = 0
    reason_counter: Counter[str] = Counter()

    retrieved = 0
    not_retrieved = 0
    extracted = 0
    ocr_needed = 0
    pending_extraction = 0

    for p in papers:
        if p.screening_status == "pending":
            pending += 1
        elif p.screening_status == "exclude":
            excluded += 1
            reason_label = (p.screening_reason or "").strip() or "Không ghi lý do"
            reason_counter[reason_label] += 1
        elif p.screening_status == "include":
            included += 1
            if p.pdf_path:
                retrieved += 1
                if p.status == "extracted":
                    extracted += 1
                elif p.status == "ocr_needed":
                    ocr_needed += 1
                else:
                    pending_extraction += 1
            else:
                not_retrieved += 1

    return PrismaStats(
        project_id=project_id,
        identification=PrismaIdentification(
            total_records_identified=total_identified,
            records_by_source=by_source,
            duplicates_removed=duplicates_removed,
            existing_skipped=existing_skipped,
            unique_records_screened=included + excluded,
        ),
        screening=PrismaScreening(
            pending=pending,
            excluded=excluded,
            included=included,
            excluded_by_reason=dict(reason_counter),
        ),
        retrieval=PrismaRetrieval(
            sought_for_retrieval=included,
            retrieved=retrieved,
            not_retrieved=not_retrieved,
        ),
        extraction=PrismaExtraction(
            extracted=extracted,
            ocr_needed=ocr_needed,
            pending_extraction=pending_extraction,
        ),
    )
