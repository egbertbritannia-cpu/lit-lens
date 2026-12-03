"""Consolidate legacy DOI collisions and enforce one primary DOI per record."""
from collections import defaultdict

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import LibraryRecord
from app.services.library import merge_records
from app.services.normalize import normalize_doi


def ensure_unique_library_dois(db: Session) -> None:
    groups: dict[str, list[int]] = defaultdict(list)
    records = db.execute(select(LibraryRecord).order_by(LibraryRecord.id)).scalars().all()
    for record in records:
        doi = normalize_doi(record.doi)
        if doi:
            groups[doi].append(record.id)
        elif record.doi:
            record.doi = None
    db.flush()
    for doi, record_ids in groups.items():
        target_id = record_ids[0]
        for source_id in record_ids[1:]:
            merge_records(db, target_id, source_id)
        target = db.get(LibraryRecord, target_id)
        assert target is not None
        target.doi = doi
        target.alternate_dois = list(dict.fromkeys(
            alias for raw in (target.alternate_dois or [])
            if (alias := normalize_doi(raw)) is not None and alias != doi
        ))
        db.flush()
    db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_library_records_doi ON library_records (doi)"))
