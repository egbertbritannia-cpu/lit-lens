"""Resolve legacy duplicate flags to their exact library identities."""
from typing import Any, cast
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models import LibraryRecord, Paper, ProjectPaperLink


def marked_duplicate_pairs(db: Session, project_id: int | None = None) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    other = aliased(Paper)
    query = (select(Paper.project_id, Paper.id, Paper.doi, other.id, other.doi)
             .join(other, Paper.possible_duplicate_of == other.id)
             .where(Paper.deleted_at.is_(None), other.deleted_at.is_(None),
                    Paper.project_id == other.project_id))
    if project_id is not None:
        query = query.where(Paper.project_id == project_id)
    rows = db.execute(query).all()
    if not rows:
        return set(), set()
    project_ids = {int(row[0]) for row in rows}
    links = db.execute(select(ProjectPaperLink.project_id, ProjectPaperLink.library_record_id,
                              ProjectPaperLink.provenance_json, LibraryRecord.doi)
                       .join(LibraryRecord, LibraryRecord.id == ProjectPaperLink.library_record_id)
                       .where(ProjectPaperLink.project_id.in_(project_ids), ProjectPaperLink.deleted_at.is_(None))).all()
    by_paper: dict[tuple[int, int], int] = {}
    by_doi: dict[tuple[int, str], int] = {}
    for row in links:
        pid = cast(int, row[0])
        record_id = cast(int, row[1])
        provenance = cast(list[dict[str, Any]] | None, row[2])
        doi = cast(str | None, row[3])
        if doi:
            by_doi[(pid, doi)] = record_id
        for entry in provenance or []:
            for key in ("review_paper_id", "migrated_from_paper_id"):
                if isinstance(entry.get(key), int):
                    by_paper[(pid, entry[key])] = record_id
    library_pairs: set[tuple[int, int]] = set()
    legacy_pairs: set[tuple[int, int]] = set()
    for pid, paper_id, doi, other_id, other_doi in rows:
        first = by_paper.get((pid, paper_id)) or (by_doi.get((pid, doi)) if doi else None)
        second = by_paper.get((pid, other_id)) or (by_doi.get((pid, other_doi)) if other_doi else None)
        if first is not None and second is not None:
            if first != second:
                library_pairs.add((min(first, second), max(first, second)))
        else:
            legacy_pairs.add((min(paper_id, other_id), max(paper_id, other_id)))
    return library_pairs, legacy_pairs
