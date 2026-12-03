"""Dashboard statistics and project activity aggregation service."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher

from rapidfuzz import fuzz
from sqlalchemy import ColumnElement, Integer, case, cast, func, select, true, tuple_
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import (
    DuplicateResolution,
    ImportBatch,
    LibraryPdfVersion,
    LibraryRecord,
    ModuleJob,
    Paper,
    Project,
    ProjectPaperLink,
    SearchRun,
)
from app.schemas import DashboardStats
from app.services.pdf_availability import pdf_is_available, session_data_dir
from app.services.duplicate_pairs import marked_duplicate_pairs

INCLUDED_STATUSES: tuple[str, ...] = ("include", "included")
EXCLUDED_STATUSES: tuple[str, ...] = ("exclude", "excluded")
_SIMILARITY_THRESHOLD = 0.75
_MIN_LENGTH_RATIO = _SIMILARITY_THRESHOLD / 1.1


@dataclass(slots=True)
class ProjectActivityMetrics:
    paper_count: int
    pending_screening_count: int
    included_count: int
    excluded_count: int
    pdf_count: int
    extracted_count: int
    stale_schema_count: int
    library_sourced_count: int
    last_activity_at: datetime


@dataclass(slots=True)
class _LibRecLite:
    id: int
    doi: str | None
    title_norm: str
    year: int | None


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _unlinked_active_paper_filter(db: Session) -> ColumnElement[bool]:
    linked_paper_id: ColumnElement[int | None]
    doi_links = (
        select(ProjectPaperLink.project_id, LibraryRecord.doi)
        .join(LibraryRecord, LibraryRecord.id == ProjectPaperLink.library_record_id)
        .where(LibraryRecord.doi == Paper.doi, ProjectPaperLink.project_id == Paper.project_id)
    )
    if db.get_bind().dialect.name == "postgresql":
        provenance = func.json_array_elements(ProjectPaperLink.provenance_json).table_valued("value").render_derived(name="provenance")
        raw_id = func.coalesce(provenance.c.value.op("->>")("review_paper_id"),
                               provenance.c.value.op("->>")("migrated_from_paper_id"))
        linked_paper_id = case((raw_id.op("~")(r"^[0-9]+$"), cast(raw_id, Integer)), else_=None)
    else:
        provenance = func.json_each(ProjectPaperLink.provenance_json).table_valued("value").alias("provenance")
        linked_paper_id = func.coalesce(
            func.json_extract(provenance.c.value, "$.review_paper_id"),
            func.json_extract(provenance.c.value, "$.migrated_from_paper_id"),
        )
    paper_links = (
        select(ProjectPaperLink.project_id, cast(linked_paper_id, Integer))
        .select_from(ProjectPaperLink)
        .join(provenance, true())
        .where(linked_paper_id.is_not(None))
    )
    return (
        Paper.deleted_at.is_(None)
        & ~tuple_(Paper.project_id, Paper.id).in_(paper_links)
        & ~doi_links.exists()
    )


def compute_project_metrics_batch(
    db: Session, projects: list[Project]
) -> dict[int, ProjectActivityMetrics]:
    """Compute summary counts and last_activity_at for a list of projects without N+1 queries."""
    if not projects:
        return {}

    project_ids = [p.id for p in projects]
    counts_by_pid: dict[int, list[int]] = {
        pid: [0, 0, 0, 0, 0, 0, 0, 0] for pid in project_ids
    }
    # Index layout:
    # 0: paper_count, 1: pending, 2: included, 3: excluded,
    # 4: pdf_count, 5: extracted_count, 6: stale_schema_count, 7: library_sourced_count

    latest_activity: dict[int, datetime] = {
        p.id: _as_utc(p.updated_at or p.created_at) for p in projects
    }

    def _merge_max(pid: int, *timestamps: datetime | None) -> None:
        current = latest_activity[pid]
        for ts in timestamps:
            if ts is not None:
                utc_ts = _as_utc(ts)
                if utc_ts > current:
                    current = utc_ts
        latest_activity[pid] = current

    active_link = ProjectPaperLink.deleted_at.is_(None)
    link_rows = db.execute(
        select(
            ProjectPaperLink.project_id,
            func.count(ProjectPaperLink.id),
            func.coalesce(func.sum(case((active_link, 1), else_=0)), 0),
            func.coalesce(
                func.sum(
                    case(
                        (active_link & (ProjectPaperLink.screening_status == "pending"), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (active_link & ProjectPaperLink.screening_status.in_(INCLUDED_STATUSES), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (active_link & ProjectPaperLink.screening_status.in_(EXCLUDED_STATUSES), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            active_link
                            & ProjectPaperLink.screening_status.in_(INCLUDED_STATUSES)
                            & ProjectPaperLink.pdf_version_id.is_not(None),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            active_link
                            & ProjectPaperLink.screening_status.in_(INCLUDED_STATUSES)
                            & ProjectPaperLink.extracted_json.is_not(None),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            active_link
                            & ProjectPaperLink.screening_status.in_(INCLUDED_STATUSES)
                            & ProjectPaperLink.extracted_json.is_not(None)
                            & (
                                ProjectPaperLink.extraction_schema_hash.is_(None)
                                | (
                                    ProjectPaperLink.extraction_schema_hash
                                    != Project.extraction_schema_hash
                                )
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (active_link & (ProjectPaperLink.source_origin == "library"), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.max(ProjectPaperLink.updated_at),
            func.max(ProjectPaperLink.added_at),
            func.max(ProjectPaperLink.deleted_at),
        )
        .join(Project, Project.id == ProjectPaperLink.project_id)
        .where(ProjectPaperLink.project_id.in_(project_ids))
        .group_by(ProjectPaperLink.project_id)
    ).all()

    pids_with_links: set[int] = set()
    for row in link_rows:
        pid = int(row[0])
        if int(row[1] or 0) > 0:
            pids_with_links.add(pid)
        acc = counts_by_pid[pid]
        for idx in range(8):
            acc[idx] += int(row[idx + 2] or 0)
        _merge_max(pid, row[10], row[11], row[12])

    pids_without_links = [pid for pid in project_ids if pid not in pids_with_links]

    paper_extracted_cond = Paper.extracted_json.is_not(None) | (Paper.status == "extracted")

    def _query_paper_rows(target_pids: list[int], active_cond: ColumnElement[bool]) -> None:
        if not target_pids:
            return
        eligibility = active_cond
        # Evaluate JSON provenance exclusion once per row, rather than repeating
        # its subqueries in every aggregate CASE expression.
        active_cond = true()
        rows = db.execute(
            select(
                Paper.project_id,
                func.coalesce(func.sum(case((active_cond, 1), else_=0)), 0),
                func.coalesce(
                    func.sum(
                        case((active_cond & (Paper.screening_status == "pending"), 1), else_=0)
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (active_cond & Paper.screening_status.in_(INCLUDED_STATUSES), 1),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (active_cond & Paper.screening_status.in_(EXCLUDED_STATUSES), 1),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                active_cond
                                & Paper.screening_status.in_(INCLUDED_STATUSES)
                                & Paper.pdf_path.is_not(None)
                                & (Paper.pdf_path != ""),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                active_cond
                                & Paper.screening_status.in_(INCLUDED_STATUSES)
                                & paper_extracted_cond,
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                active_cond
                                & Paper.screening_status.in_(INCLUDED_STATUSES)
                                & paper_extracted_cond
                                & (
                                    Paper.extraction_schema_hash.is_(None)
                                    | (
                                        Paper.extraction_schema_hash
                                        != Project.extraction_schema_hash
                                    )
                                ),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.max(Paper.updated_at),
                func.max(Paper.created_at),
                func.max(Paper.deleted_at),
            )
            .join(Project, Project.id == Paper.project_id)
            .where(Paper.project_id.in_(target_pids), eligibility)
            .group_by(Paper.project_id)
        ).all()
        for row in rows:
            pid = int(row[0])
            acc = counts_by_pid[pid]
            for idx in range(7):
                acc[idx] += int(row[idx + 1] or 0)
            _merge_max(pid, row[8], row[9], row[10])

    _query_paper_rows(pids_without_links, Paper.deleted_at.is_(None))
    _query_paper_rows(list(pids_with_links), _unlinked_active_paper_filter(db))
    for pid, updated, created, deleted in db.execute(select(
        Paper.project_id, func.max(Paper.updated_at), func.max(Paper.created_at), func.max(Paper.deleted_at)
    ).where(Paper.project_id.in_(project_ids)).group_by(Paper.project_id)).all():
        _merge_max(int(pid), updated, created, deleted)

    # A stored path or version ID is not proof that the PDF is still readable.
    # Recalculate this metric from the same files that the application can serve.
    for counts in counts_by_pid.values():
        counts[4] = 0
    data_dir = session_data_dir(db)
    pdf_availability: dict[str, bool] = {}

    def available(path: str | None) -> bool:
        if not path:
            return False
        if path not in pdf_availability:
            pdf_availability[path] = pdf_is_available(path, data_dir)
        return pdf_availability[path]

    link_pdfs = db.execute(
        select(ProjectPaperLink.project_id, LibraryPdfVersion.file_path)
        .join(LibraryPdfVersion, LibraryPdfVersion.id == ProjectPaperLink.pdf_version_id)
        .where(ProjectPaperLink.project_id.in_(project_ids), active_link,
               ProjectPaperLink.screening_status.in_(INCLUDED_STATUSES))
    ).all()
    for pid, path in link_pdfs:
        if available(path):
            counts_by_pid[int(pid)][4] += 1
    for selected_ids, active_filter in (
        (pids_without_links, Paper.deleted_at.is_(None)),
        (list(pids_with_links), _unlinked_active_paper_filter(db)),
    ):
        if not selected_ids:
            continue
        paper_pdfs = db.execute(
            select(Paper.project_id, Paper.pdf_path)
            .where(Paper.project_id.in_(selected_ids), Paper.screening_status.in_(INCLUDED_STATUSES),
                   Paper.pdf_path.is_not(None), active_filter)
        ).all()
        for pid, paper_path in paper_pdfs:
            if available(paper_path):
                counts_by_pid[int(pid)][4] += 1

    for row in db.execute(
        select(
            SearchRun.project_id,
            func.max(SearchRun.created_at),
            func.max(SearchRun.started_at),
            func.max(SearchRun.finished_at),
        )
        .where(SearchRun.project_id.in_(project_ids))
        .group_by(SearchRun.project_id)
    ).all():
        _merge_max(int(row[0]), row[1], row[2], row[3])

    for row in db.execute(
        select(
            ModuleJob.project_id,
            func.max(ModuleJob.created_at),
            func.max(ModuleJob.started_at),
            func.max(ModuleJob.finished_at),
        )
        .where(ModuleJob.project_id.in_(project_ids))
        .group_by(ModuleJob.project_id)
    ).all():
        _merge_max(int(row[0]), row[1], row[2], row[3])

    for row in db.execute(
        select(
            ImportBatch.project_id,
            func.max(ImportBatch.created_at),
            func.max(ImportBatch.started_at),
            func.max(ImportBatch.finished_at),
        )
        .where(ImportBatch.project_id.in_(project_ids))
        .group_by(ImportBatch.project_id)
    ).all():
        _merge_max(int(row[0]), row[1], row[2], row[3])

    results: dict[int, ProjectActivityMetrics] = {}
    for p in projects:
        c = counts_by_pid[p.id]
        results[p.id] = ProjectActivityMetrics(
            paper_count=c[0],
            pending_screening_count=c[1],
            included_count=c[2],
            excluded_count=c[3],
            pdf_count=c[4],
            extracted_count=c[5],
            stale_schema_count=c[6],
            library_sourced_count=c[7],
            last_activity_at=latest_activity[p.id],
        )
    return results


def compute_project_metrics(db: Session, project: Project) -> ProjectActivityMetrics:
    return compute_project_metrics_batch(db, [project])[project.id]


def _pair_title_similarity(
    title_a: str, year_a: int | None, title_b: str, year_b: int | None
) -> float:
    similarity = SequenceMatcher(None, title_a, title_b).ratio()
    if year_a is not None and year_b is not None and year_a == year_b:
        similarity *= 1.1
    return min(similarity, 1.0)


def _candidate_pairs_from_library_records(
    records: list[_LibRecLite],
) -> list[tuple[int, int]]:
    n = len(records)
    if n <= 1:
        return []
    if n <= 300:
        return [(i, j) for i in range(n) for j in range(i + 1, n)]

    # Fast blocking for larger projects (> 300 records)
    candidate_set: set[tuple[int, int]] = set()

    # 1. Exact DOI collisions
    doi_buckets: dict[str, list[int]] = defaultdict(list)
    for idx, rec in enumerate(records):
        if rec.doi:
            doi_buckets[rec.doi].append(idx)
    for idxs in doi_buckets.values():
        if len(idxs) > 1:
            for a_pos in range(len(idxs)):
                for b_pos in range(a_pos + 1, len(idxs)):
                    i, j = idxs[a_pos], idxs[b_pos]
                    candidate_set.add((min(i, j), max(i, j)))

    # Exact titles must remain candidates even when every word is common.
    title_buckets: dict[str, list[int]] = defaultdict(list)
    for idx, rec in enumerate(records):
        if rec.title_norm:
            title_buckets[rec.title_norm].append(idx)
    for idxs in title_buckets.values():
        for a_pos in range(len(idxs)):
            for b_pos in range(a_pos + 1, len(idxs)):
                candidate_set.add((idxs[a_pos], idxs[b_pos]))

    # 2. Word-token inverted index skipping ultra-common tokens
    doc_freq: dict[str, int] = defaultdict(int)
    rec_tokens: list[list[str]] = []
    for rec in records:
        words = list(dict.fromkeys(w for w in rec.title_norm.split() if len(w) >= 3))
        if not words:
            words = list(dict.fromkeys(rec.title_norm.split()))
        rec_tokens.append(words)
        for w in words:
            doc_freq[w] += 1

    max_bucket_size = max(40, int(n * 0.15))
    token_buckets: dict[str, list[int]] = defaultdict(list)
    for idx, words in enumerate(rec_tokens):
        rare_words = [w for w in words if doc_freq[w] <= max_bucket_size]
        if not rare_words and words:
            rarest = min(words, key=lambda w: doc_freq[w])
            if doc_freq[rarest] <= 200:
                rare_words = [rarest]
        for w in rare_words:
            token_buckets[w].append(idx)

    for idxs in token_buckets.values():
        if len(idxs) > 1:
            for a_pos in range(len(idxs)):
                for b_pos in range(a_pos + 1, len(idxs)):
                    i, j = idxs[a_pos], idxs[b_pos]
                    candidate_set.add((min(i, j), max(i, j)))

    return sorted(candidate_set)


def _count_duplicate_suspects(db: Session, project_id: int) -> tuple[int, int]:
    dismissed_rows = db.execute(
        select(DuplicateResolution.record_a_id, DuplicateResolution.record_b_id).where(
            DuplicateResolution.decision == "separate"
        )
    ).all()
    dismissed: set[tuple[int, int]] = {
        (min(int(a), int(b)), max(int(a), int(b))) for a, b in dismissed_rows
    }

    lib_rows_raw = db.execute(
        select(
            LibraryRecord.id,
            LibraryRecord.doi,
            LibraryRecord.title_norm,
            LibraryRecord.year,
        )
        .join(
            ProjectPaperLink,
            ProjectPaperLink.library_record_id == LibraryRecord.id,
        )
        .where(
            ProjectPaperLink.project_id == project_id,
            ProjectPaperLink.deleted_at.is_(None),
        )
        .order_by(LibraryRecord.id.asc())
    ).all()

    lib_rows = [
        _LibRecLite(
            id=int(r[0]),
            doi=r[1],
            title_norm=str(r[2] or ""),
            year=int(r[3]) if r[3] is not None else None,
        )
        for r in lib_rows_raw
    ]

    suspect_pairs: set[tuple[str, int, int]] = set()

    for i, j in _candidate_pairs_from_library_records(lib_rows):
        rec_a = lib_rows[i]
        rec_b = lib_rows[j]
        pair_key = (min(rec_a.id, rec_b.id), max(rec_a.id, rec_b.id))
        if pair_key in dismissed:
            continue
        if rec_a.doi and rec_b.doi and rec_a.doi == rec_b.doi:
            suspect_pairs.add(("lib", pair_key[0], pair_key[1]))
            continue
        la = len(rec_a.title_norm)
        lb = len(rec_b.title_norm)
        if la == 0 or lb == 0:
            continue
        if (2.0 * min(la, lb) / (la + lb)) < _MIN_LENGTH_RATIO:
            continue
        # Indel similarity is an upper bound for SequenceMatcher. Account for
        # the year bonus before running the more expensive exact comparison.
        year_bonus = 1.1 if rec_a.year is not None and rec_a.year == rec_b.year else 1.0
        minimum_ratio = 100 * _SIMILARITY_THRESHOLD / year_bonus
        if fuzz.ratio(rec_a.title_norm, rec_b.title_norm) < minimum_ratio:
            continue
        score = _pair_title_similarity(
            rec_a.title_norm, rec_a.year, rec_b.title_norm, rec_b.year
        )
        if score >= _SIMILARITY_THRESHOLD:
            suspect_pairs.add(("lib", pair_key[0], pair_key[1]))

    marked, legacy = marked_duplicate_pairs(db, project_id)
    for a, b in marked - dismissed:
        suspect_pairs.add(("lib", a, b))
    library_count = len(suspect_pairs)
    return library_count + len(legacy), library_count


def get_dashboard_stats(db: Session, project_id: int) -> DashboardStats:
    """Return full dashboard progress, pending-work counts, and last activity for a project."""
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(
            status_code=404,
            code="PROJECT_NOT_FOUND",
            message=f"Không tìm thấy dự án #{project_id}.",
        )

    metrics = compute_project_metrics(db, project)
    duplicate_suspects_count, library_duplicate_suspects_count = _count_duplicate_suspects(db, project_id)

    screened_count = metrics.included_count + metrics.excluded_count
    missing_pdf_count = max(0, metrics.included_count - metrics.pdf_count)

    return DashboardStats(
        project_id=project.id,
        project_name=project.name,
        research_question=project.research_question,
        inclusion_criteria=project.inclusion_criteria,
        exclusion_criteria=project.exclusion_criteria,
        extraction_schema_hash=project.extraction_schema_hash,
        total_papers=metrics.paper_count,
        pending_screening_count=metrics.pending_screening_count,
        included_count=metrics.included_count,
        excluded_count=metrics.excluded_count,
        screened_count=screened_count,
        pdf_count=metrics.pdf_count,
        missing_pdf_count=missing_pdf_count,
        extracted_count=metrics.extracted_count,
        stale_schema_count=metrics.stale_schema_count,
        duplicate_suspects_count=duplicate_suspects_count,
        library_duplicate_suspects_count=library_duplicate_suspects_count,
        library_sourced_count=metrics.library_sourced_count,
        last_activity_at=metrics.last_activity_at,
    )
