from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Paper, PaperSource
from app.services.normalize import PaperCandidate, normalize_candidate, normalize_title

DedupAction = Literal["inserted", "merged", "inserted_flagged", "existing_skipped"]


@dataclass(slots=True)
class UpsertResult:
    action: DedupAction
    paper_id: int
    possible_duplicate_of: int | None = None
    similarity: float | None = None


def _years_compatible(y1: int | None, y2: int | None) -> bool:
    if y1 is None or y2 is None:
        return True
    return abs(y1 - y2) <= 1


def _merge_paper_fields(target: Paper, cand: PaperCandidate) -> None:
    if cand.abstract and (not target.abstract or len(cand.abstract) > len(target.abstract)):
        target.abstract = cand.abstract
    if cand.citations > target.citations:
        target.citations = cand.citations
    if cand.is_open_access and not target.is_open_access:
        target.is_open_access = True
    if cand.oa_url and not target.oa_url:
        target.oa_url = cand.oa_url
    if cand.venue and not target.venue:
        target.venue = cand.venue
    if cand.authors and (not target.authors or len(cand.authors) > len(target.authors)):
        target.authors = list(cand.authors)
    if cand.year is not None and target.year is None:
        target.year = cand.year
    if cand.doi and not target.doi:
        target.doi = cand.doi


def _ensure_source_record(
    db: Session,
    paper_id: int,
    run_id: int,
    cand: PaperCandidate,
    store_raw_json: bool,
) -> bool:
    existing_ps = db.execute(
        select(PaperSource).where(
            PaperSource.paper_id == paper_id,
            PaperSource.source == cand.source,
            PaperSource.source_id == cand.source_id,
        )
    ).scalar_one_or_none()
    if existing_ps is not None:
        return False
    db.add(
        PaperSource(
            paper_id=paper_id,
            source=cand.source,
            source_id=cand.source_id,
            run_id=run_id,
            raw=cand.raw if store_raw_json else None,
        )
    )
    return True


def upsert_candidate(
    db: Session,
    project_id: int,
    run_id: int,
    candidate: PaperCandidate,
    dedup_enabled: bool = True,
    store_raw_json: bool = False,
) -> UpsertResult:
    cand = normalize_candidate(candidate)
    title_norm = normalize_title(cand.title)

    # 1. Exact source identity check inside this project (idempotent re-run)
    existing_by_source = db.execute(
        select(Paper)
        .join(PaperSource, PaperSource.paper_id == Paper.id)
        .where(
            Paper.project_id == project_id,
            PaperSource.source == cand.source,
            PaperSource.source_id == cand.source_id,
        )
    ).scalar_one_or_none()

    if existing_by_source is not None:
        if existing_by_source.deleted_at is not None:
            return UpsertResult(action="existing_skipped", paper_id=existing_by_source.id)
        _merge_paper_fields(existing_by_source, cand)
        return UpsertResult(action="existing_skipped", paper_id=existing_by_source.id)

    # 2. Exact DOI match inside this project (always enforced so UNIQUE(project_id, doi) holds)
    if cand.doi is not None:
        existing_by_doi = db.execute(
            select(Paper).where(
                Paper.project_id == project_id,
                Paper.doi == cand.doi,
            )
        ).scalar_one_or_none()

        if existing_by_doi is not None:
            if existing_by_doi.deleted_at is not None:
                return UpsertResult(action="existing_skipped", paper_id=existing_by_doi.id)
            _merge_paper_fields(existing_by_doi, cand)
            added = _ensure_source_record(
                db, existing_by_doi.id, run_id, cand, store_raw_json
            )
            action: DedupAction = "merged" if added else "existing_skipped"
            return UpsertResult(action=action, paper_id=existing_by_doi.id)

    # 3. Fuzzy title deduplication when dedup_enabled and DOI did not match
    possible_dup_id: int | None = None
    possible_dup_sim: float | None = None

    if dedup_enabled and title_norm:
        candidates_in_proj = (
            db.execute(
                select(Paper).where(
                    Paper.project_id == project_id,
                    Paper.deleted_at.is_(None),
                )
            )
            .scalars()
            .all()
        )
        best_match: Paper | None = None
        best_sim = 0.0
        for p in candidates_in_proj:
            if not _years_compatible(cand.year, p.year):
                continue
            if cand.doi is not None and p.doi is not None and cand.doi != p.doi:
                continue
            sim = fuzz.ratio(title_norm, p.title_norm) / 100.0
            if sim > best_sim:
                best_sim = sim
                best_match = p

        if best_match is not None and best_sim >= 0.95:
            _merge_paper_fields(best_match, cand)
            added = _ensure_source_record(
                db, best_match.id, run_id, cand, store_raw_json
            )
            action = "merged" if added else "existing_skipped"
            return UpsertResult(action=action, paper_id=best_match.id)

        if best_match is not None and 0.85 <= best_sim < 0.95:
            possible_dup_id = best_match.id
            possible_dup_sim = round(best_sim, 4)

    # 4. Insert new Paper
    new_paper = Paper(
        project_id=project_id,
        doi=cand.doi,
        title=cand.title,
        title_norm=title_norm or cand.title.lower(),
        year=cand.year,
        authors=cand.authors,
        venue=cand.venue,
        abstract=cand.abstract,
        citations=cand.citations,
        is_open_access=cand.is_open_access,
        oa_url=cand.oa_url,
        screening_status="pending",
        status="metadata_only",
        possible_duplicate_of=possible_dup_id,
        duplicate_similarity=possible_dup_sim,
        first_run_id=run_id,
    )
    db.add(new_paper)
    db.flush()
    _ensure_source_record(db, new_paper.id, run_id, cand, store_raw_json)

    if possible_dup_id is not None:
        return UpsertResult(
            action="inserted_flagged",
            paper_id=new_paper.id,
            possible_duplicate_of=possible_dup_id,
            similarity=possible_dup_sim,
        )
    return UpsertResult(action="inserted", paper_id=new_paper.id)
