"""Migration script to move data from papers table to library model."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    LibraryPdfVersion,
    LibraryRecord,
    Paper,
    ProjectPaperLink,
)
from app.services.normalize import normalize_doi, normalize_title
from app.models import utcnow

logger = logging.getLogger(__name__)


@dataclass
class MigrationResult:
    """Result of migration operation."""

    n_library_records_created: int = 0
    n_links_created: int = 0
    n_pdfs_moved: int = 0
    missing_pdfs: list[str] = field(default_factory=list)
    duplicate_suspects: list[dict[str, Any]] = field(default_factory=list)
    same_project_doi_collisions: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def compute_file_hash(file_path: Path) -> str:
    """Compute SHA256 hash of a file."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for byte_block in iter(lambda: f.read(4096), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()


def _copy_pdf_atomic(src: Path, dest: Path) -> None:
    tmp_path = dest.with_suffix(".pdf.tmp")
    shutil.copy2(src, tmp_path)
    os.replace(tmp_path, dest)


def _matches_hash(path: Path, file_hash: str) -> bool:
    try:
        return path.is_file() and compute_file_hash(path) == file_hash
    except OSError:
        return False


def _paper_group_key(paper: Paper) -> tuple[str | None, str]:
    norm_doi = normalize_doi(paper.doi)
    if norm_doi:
        return (norm_doi, "")
    return (None, str(paper.id))


def migrate_to_library(
    db: Session,
    dry_run: bool = False,
    data_dir: Path | str | None = None,
) -> MigrationResult:
    """
    Migrate data from papers table to library model.

    Idempotent and resumable:
    1. Verifies `<DATA_DIR>/library/pdfs` is writable before touching DB.
    2. Creates `library_records` for unique DOIs and individual papers when DOI is absent.
    3. Includes soft-deleted papers and preserves `deleted_at` onto `ProjectPaperLink`.
    4. Copies unique PDFs atomically and verifies file existence, size > 0, and SHA-256.
    5. Records missing PDFs and same-project duplicate-DOI collisions without crashing.
    """
    result = MigrationResult()

    resolved_data_dir = Path("/data") if data_dir is None else Path(data_dir)
    library_pdf_dir = resolved_data_dir / "library" / "pdfs"

    # Pre-flight write check (BR-PL-06)
    try:
        library_pdf_dir.mkdir(parents=True, exist_ok=True)
        test_file = library_pdf_dir / ".write_test"
        test_file.write_text("test", encoding="utf-8")
        test_file.unlink()
    except Exception as exc:
        result.errors.append(f"Cannot write to {library_pdf_dir}: {exc}")
        return result

    # Include all papers (including soft-deleted) ordered deterministically
    papers = (
        db.execute(select(Paper).order_by(Paper.project_id.asc(), Paper.deleted_at.is_not(None), Paper.id.asc()))
        .scalars()
        .all()
    )

    if not papers:
        logger.info("No papers to migrate")
        return result

    # Pre-compute groupings
    grouped_papers: dict[tuple[str | None, str], list[Paper]] = {}
    for paper in papers:
        key = _paper_group_key(paper)
        grouped_papers.setdefault(key, []).append(paper)

    existing_records: dict[tuple[str | None, str], LibraryRecord] = {}
    created_records: list[LibraryRecord] = []
    records = db.execute(select(LibraryRecord)).scalars().all()
    by_doi: dict[str, LibraryRecord] = {}
    by_paper_id: dict[int, LibraryRecord] = {}
    for record in records:
        for raw_doi in [record.doi, *(record.alternate_dois or [])]:
            normalized = normalize_doi(raw_doi)
            if normalized:
                by_doi.setdefault(normalized, record)
        for item in (record.metadata_sources or {}).get("legacy_metadata", []):
            if isinstance(item, dict) and isinstance(item.get("paper_id"), int):
                by_paper_id[item["paper_id"]] = record
    for link in db.execute(select(ProjectPaperLink)).scalars().all():
        link_record = db.get(LibraryRecord, link.library_record_id)
        if link_record is not None:
            for item in link.provenance_json or []:
                paper_id = item.get("migrated_from_paper_id") or item.get("review_paper_id")
                if isinstance(paper_id, int):
                    by_paper_id[paper_id] = link_record

    # First pass: create or match LibraryRecord for each unique key
    for key, group in grouped_papers.items():
        norm_doi, _title_norm = key
        rep = group[0]
        existing = by_doi.get(norm_doi) if norm_doi else by_paper_id.get(rep.id)

        def record_legacy_metadata(record: LibraryRecord) -> None:
            metadata = dict(record.metadata_sources or {})
            snapshots = list(metadata.get("legacy_metadata") or [])
            recorded = {item.get("paper_id") for item in snapshots if isinstance(item, dict)}
            for original in group:
                if original.id not in recorded:
                    snapshots.append({"paper_id": original.id, "project_id": original.project_id,
                                      "doi": original.doi, "title": original.title, "year": original.year,
                                      "authors": list(original.authors or []), "venue": original.venue,
                                      "abstract": original.abstract, "citations": original.citations,
                                      "pdf_path": original.pdf_path})
            metadata["legacy_metadata"] = snapshots
            record.metadata_sources = metadata

        if existing is not None:
            record_legacy_metadata(existing)
            existing_records[key] = existing
            continue

        max_citations = max((p.citations or 0) for p in group)
        merged_authors: list[str] = []
        seen_authors: set[str] = set()
        for p in group:
            for a in p.authors or []:
                if a not in seen_authors:
                    seen_authors.add(a)
                    merged_authors.append(a)

        best_abstract = max(
            (p.abstract for p in group if p.abstract),
            key=len,
            default=None,
        )
        best_year = next((p.year for p in group if p.year is not None), None)
        best_venue = next((p.venue for p in group if p.venue), None)
        best_oa = any(p.is_open_access for p in group)
        best_oa_url = next((p.oa_url for p in group if p.oa_url), None)

        library_record = LibraryRecord(
            doi=norm_doi,
            title=rep.title,
            title_norm=rep.title_norm or normalize_title(rep.title),
            year=best_year,
            authors=merged_authors,
            venue=best_venue,
            abstract=best_abstract,
            citations=max_citations,
            is_open_access=best_oa,
            oa_url=best_oa_url,
            alternate_dois=[],
            metadata_sources={"migrated": True},
        )
        db.add(library_record)
        db.flush()

        record_legacy_metadata(library_record)
        if norm_doi:
            by_doi[norm_doi] = library_record
        else:
            by_paper_id[rep.id] = library_record

        existing_records[key] = library_record
        created_records.append(library_record)
        result.n_library_records_created += 1
        logger.info(
            "Created library record %s for DOI=%s, title=%s",
            library_record.id,
            norm_doi,
            rep.title[:50],
        )

    # Save record identity and legacy metadata before processing individual files.
    # This also allows a no-DOI record to be found if the process stops before its link is created.
    if not dry_run:
        db.commit()

    # Check title similarity across newly created / existing records without matching DOIs
    if len(created_records) > 1:
        from app.services.dashboard import _LibRecLite, _candidate_pairs_from_library_records, _pair_title_similarity
        lightweight = [_LibRecLite(id=r.id, doi=r.doi, title_norm=r.title_norm, year=r.year) for r in created_records]
        for left, right in _candidate_pairs_from_library_records(lightweight):
            rec_a, rec_b = created_records[left], created_records[right]
            if rec_a.doi and rec_b.doi and rec_a.doi == rec_b.doi:
                continue
            sim = _pair_title_similarity(rec_a.title_norm, None, rec_b.title_norm, None)
            if sim >= 0.85:
                result.duplicate_suspects.append(
                    {"record_a_id": rec_a.id, "record_b_id": rec_b.id,
                     "title_a": rec_a.title, "title_b": rec_b.title, "similarity": round(sim, 4)}
                )

    # Second pass: create ProjectPaperLink and move PDFs
    pdf_version_tracker: dict[tuple[int, str], int] = {}
    seen_project_record_in_run: dict[tuple[int, int], int] = {}

    for paper in papers:
        key = _paper_group_key(paper)
        library_record = existing_records[key]
        pair_key = (paper.project_id, library_record.id)

        collision = pair_key in seen_project_record_in_run
        if collision:
            result.same_project_doi_collisions.append(
                {
                    "project_id": paper.project_id,
                    "library_record_id": library_record.id,
                    "kept_paper_id": seen_project_record_in_run[pair_key],
                    "colliding_paper_id": paper.id,
                    "doi": library_record.doi,
                }
            )
            logger.warning(
                "Same-project DOI/title collision for project=%s record=%s (paper=%s)",
                paper.project_id,
                library_record.id,
                paper.id,
            )
        else:
            seen_project_record_in_run[pair_key] = paper.id

        existing_link = db.execute(
            select(ProjectPaperLink).where(
                ProjectPaperLink.project_id == paper.project_id,
                ProjectPaperLink.library_record_id == library_record.id,
            )
        ).scalar_one_or_none()

        # Older migrations may have linked a removed row even though another
        # row for the same DOI is still active. Keep the removed review as
        # history and make the active row the canonical project entry.
        if (not collision and existing_link is not None and existing_link.deleted_at is not None
                and paper.deleted_at is None and not any(
                    entry.get("review_paper_id") == paper.id or entry.get("migrated_from_paper_id") == paper.id
                    for entry in (existing_link.provenance_json or []))):
            provenance = list(existing_link.provenance_json or [])
            original_id = next((entry.get("review_paper_id") or entry.get("migrated_from_paper_id")
                                for entry in provenance
                                if entry.get("review_paper_id") or entry.get("migrated_from_paper_id")), None)
            if isinstance(original_id, int):
                original = db.get(Paper, original_id)
                if original is not None:
                    provenance.append({"merged_paper_id": original.id, "screening_status": original.screening_status,
                                       "screening_reason": original.screening_reason, "extracted_json": original.extracted_json,
                                       "extraction_schema_hash": original.extraction_schema_hash,
                                       "extraction_edited": original.extraction_edited,
                                       "extraction_error": original.extraction_error,
                                       "markdown_content": original.markdown_content,
                                       "pdf_version_id": existing_link.pdf_version_id,
                                       "deleted_at": original.deleted_at.isoformat() if original.deleted_at else None})
            provenance = [{key: value for key, value in entry.items()
                           if key not in ("review_paper_id", "migrated_from_paper_id")} for entry in provenance]
            existing_link.provenance_json = [*provenance, {"origin": "search", "migrated_from_paper_id": paper.id}]
            existing_link.screening_status = paper.screening_status
            existing_link.screening_reason = paper.screening_reason
            existing_link.extracted_json = paper.extracted_json
            existing_link.extraction_schema_hash = paper.extraction_schema_hash
            existing_link.extraction_edited = paper.extraction_edited
            existing_link.extraction_error = paper.extraction_error
            existing_link.markdown_content = paper.markdown_content
            existing_link.truncated_for_llm = paper.truncated_for_llm
            existing_link.pdf_version_id = None
            existing_link.deleted_at = None
            existing_link.first_run_id = paper.first_run_id
            if not dry_run:
                db.commit()

        if not collision and existing_link is not None and existing_link.pdf_version_id is not None:
            existing_version = db.get(LibraryPdfVersion, existing_link.pdf_version_id)
            version_file = Path(existing_version.file_path) if existing_version is not None else None
            if (existing_version is not None and version_file is not None
                    and _matches_hash(version_file, existing_version.file_hash)):
                if not dry_run:
                    paper.pdf_path = existing_version.file_path
                    db.commit()
                logger.debug("Link already exists for paper %s", paper.id)
                continue
            if existing_version is not None and version_file is not None:
                snapshots = (library_record.metadata_sources or {}).get("legacy_metadata", [])
                original_path = next((item.get("pdf_path") for item in snapshots
                                      if isinstance(item, dict) and item.get("paper_id") == paper.id), None)
                if isinstance(original_path, str) and _matches_hash(Path(original_path), existing_version.file_hash):
                    destination = version_file.resolve()
                    if destination.is_relative_to(library_pdf_dir.resolve()):
                        if not dry_run:
                            _copy_pdf_atomic(Path(original_path), destination)
                            if not _matches_hash(destination, existing_version.file_hash):
                                result.errors.append(f"SHA-256 verification failed for recovered PDF of paper {paper.id}")
                                continue
                            paper.pdf_path = str(destination)
                            db.commit()
                        continue
            if (existing_version is not None and version_file is not None and version_file.is_file()
                    and paper.pdf_path and Path(paper.pdf_path).resolve() == version_file.resolve()):
                result.errors.append(f"PDF checksum mismatch for paper {paper.id}: {version_file}")
                continue
        if not collision and existing_link is not None and not paper.pdf_path:
            continue
        if not collision and existing_link is not None and not any(
            entry.get("migrated_from_paper_id") == paper.id or entry.get("review_paper_id") == paper.id
            for entry in (existing_link.provenance_json or [])
        ):
            logger.warning("Existing link is not associated with paper %s; skipping PDF", paper.id)
            continue

        pdf_version_id: int | None = None
        if paper.pdf_path:
            pdf_path = Path(paper.pdf_path)
            if not pdf_path.is_file():
                warning_msg = f"Missing PDF for paper {paper.id}: {paper.pdf_path}"
                result.missing_pdfs.append(warning_msg)
                logger.warning(warning_msg)
            else:
                try:
                    file_hash = compute_file_hash(pdf_path)
                    file_size = pdf_path.stat().st_size
                    if file_size <= 0:
                        warning_msg = f"Empty PDF file for paper {paper.id}: {paper.pdf_path}"
                        result.missing_pdfs.append(warning_msg)
                        logger.warning(warning_msg)
                    else:
                        version_key = (library_record.id, file_hash)
                        if version_key in pdf_version_tracker:
                            pdf_version_id = pdf_version_tracker[version_key]
                        else:
                            existing_versions = (
                                db.execute(
                                    select(LibraryPdfVersion).where(
                                        LibraryPdfVersion.library_record_id == library_record.id
                                    )
                                )
                                .scalars()
                                .all()
                            )
                            existing_with_hash = [
                                v for v in existing_versions if v.file_hash == file_hash
                            ]
                            if existing_with_hash:
                                version = existing_with_hash[0]
                                destination = Path(version.file_path).resolve()
                                valid = _matches_hash(destination, file_hash)
                                if not valid and not dry_run:
                                    if not destination.is_relative_to(library_pdf_dir.resolve()):
                                        raise ValueError("Existing PDF version is outside the library directory")
                                    _copy_pdf_atomic(pdf_path, destination)
                                    valid = _matches_hash(destination, file_hash)
                                if valid or dry_run:
                                    pdf_version_id = version.id
                                    pdf_version_tracker[version_key] = pdf_version_id
                                else:
                                    result.errors.append(f"SHA-256 verification failed for recovered PDF of paper {paper.id}")
                            else:
                                next_version = (
                                    max((v.version for v in existing_versions), default=0) + 1
                                )
                                new_pdf_path = (
                                    library_pdf_dir / f"{library_record.id}_v{next_version}.pdf"
                                )
                                verified = True
                                if not dry_run:
                                    _copy_pdf_atomic(pdf_path, new_pdf_path)
                                    if (
                                        not new_pdf_path.is_file()
                                        or new_pdf_path.stat().st_size <= 0
                                        or compute_file_hash(new_pdf_path) != file_hash
                                    ):
                                        verified = False
                                        result.errors.append(
                                            f"SHA-256 verification failed for copied PDF of paper {paper.id}"
                                        )
                                if verified:
                                    pdf_version = LibraryPdfVersion(
                                        library_record_id=library_record.id,
                                        version=next_version,
                                        file_path=str(new_pdf_path),
                                        file_hash=file_hash,
                                        file_size_bytes=file_size,
                                        source_description=f"Migrated from paper {paper.id}",
                                    )
                                    db.add(pdf_version)
                                    db.flush()
                                    pdf_version_id = pdf_version.id
                                    pdf_version_tracker[version_key] = pdf_version_id
                                    result.n_pdfs_moved += 1
                                    logger.info(
                                        "Moved PDF for paper %s to version %s",
                                        paper.id,
                                        next_version,
                                    )
                except Exception as exc:
                    error_msg = f"Failed to migrate PDF for paper {paper.id}: {exc}"
                    result.errors.append(error_msg)
                    logger.error(error_msg)

        if pdf_version_id is not None and not dry_run:
            migrated_version = db.get(LibraryPdfVersion, pdf_version_id)
            if migrated_version is not None:
                paper.pdf_path = migrated_version.file_path

        if collision and existing_link is not None:
            provenance = list(existing_link.provenance_json or [])
            history = next((dict(entry) for entry in provenance if entry.get("merged_paper_id") == paper.id), None)
            if history is None:
                history = {"merged_paper_id": paper.id, "screening_status": paper.screening_status,
                           "screening_reason": paper.screening_reason, "extracted_json": paper.extracted_json,
                           "extraction_schema_hash": paper.extraction_schema_hash,
                           "extraction_edited": paper.extraction_edited, "extraction_error": paper.extraction_error,
                           "markdown_content": paper.markdown_content,
                           "deleted_at": paper.deleted_at.isoformat() if paper.deleted_at else None}
            if pdf_version_id is not None:
                history["pdf_version_id"] = pdf_version_id
            provenance = [entry for entry in provenance if entry.get("merged_paper_id") != paper.id]
            existing_link.provenance_json = [*provenance, history]
            if paper.deleted_at is None:
                paper.deleted_at = utcnow()
            if not dry_run:
                db.commit()
            continue

        if existing_link is not None:
            if pdf_version_id is not None:
                existing_link.pdf_version_id = pdf_version_id
                if not dry_run:
                    db.commit()
            continue

        link = ProjectPaperLink(
            project_id=paper.project_id,
            library_record_id=library_record.id,
            screening_status=paper.screening_status or "pending",
            screening_reason=paper.screening_reason,
            extracted_json=paper.extracted_json,
            extraction_schema_hash=paper.extraction_schema_hash,
            extraction_edited=paper.extraction_edited,
            extraction_error=paper.extraction_error,
            pdf_version_id=pdf_version_id,
            markdown_content=paper.markdown_content,
            truncated_for_llm=paper.truncated_for_llm,
            first_run_id=paper.first_run_id,
            deleted_at=paper.deleted_at,
            source_origin="search",
            provenance_json=[
                {"origin": "search", "migrated_from_paper_id": paper.id}
            ],
        )
        db.add(link)
        result.n_links_created += 1
        if not dry_run:
            db.commit()
        logger.debug("Created link for paper %s -> library record %s", paper.id, library_record.id)

    if not dry_run:
        db.commit()
        logger.info(
            "Migration complete: %s records, %s links, %s PDFs moved",
            result.n_library_records_created,
            result.n_links_created,
            result.n_pdfs_moved,
        )
    else:
        db.rollback()
        logger.info(
            "Dry run complete: would create %s records, %s links, move %s PDFs",
            result.n_library_records_created,
            result.n_links_created,
            result.n_pdfs_moved,
        )

    return result
