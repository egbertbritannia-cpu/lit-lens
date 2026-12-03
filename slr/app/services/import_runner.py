"""Background runner and enrichment service for CSV / DOI imports."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from app.services.papers_compat import ensure_paper_for_link
from app.db import begin_sqlite_write
from app.services.file_storage import materialize_file

from app.config import Settings
from app.models import (
    ImportBatch,
    ImportRowCorrection,
    LibraryPdfVersion,
    LibraryRecord,
    ProjectPaperLink,
    utcnow,
)
from app.services.http_retry import SourceBlockedError, SourceRequestError, request_with_retry
from app.services.import_parser import (
    parse_csv,
    unescape_formula,
    validate_doi,
)
from app.services.normalize import normalize_doi, normalize_title, reconstruct_abstract
from app.services.library_identity import doi_matches
from app.services.pdf_availability import pdf_is_available, session_data_dir

logger = logging.getLogger(__name__)

IMPORT_TIMEOUT_SECONDS = 1800  # 30 minutes (D-PL-04)


def _record_conflict(
    metadata_sources: dict[str, Any],
    *,
    field: str,
    old: Any,
    new: Any,
    source: str,
) -> None:
    conflicts = list(metadata_sources.get("conflicts") or [])
    conflicts.append(
        {
            "field": field,
            "old": old,
            "new": new,
            "source": source,
            "recorded_at": utcnow().isoformat(),
        }
    )
    metadata_sources["conflicts"] = conflicts


def create_or_update_library_record(
    db: Session,
    data: dict[str, Any],
    *,
    source_label: str = "csv_import",
) -> tuple[LibraryRecord, bool]:
    """
    Create or update a LibraryRecord matching by normalized DOI.

    Updates incoming non-empty fields on match while preserving conflict history in
    `metadata_sources["conflicts"]`.
    """
    norm_doi = normalize_doi(data.get("doi"))
    raw_title = str(data.get("title") or "").strip()
    if not raw_title and norm_doi:
        raw_title = f"DOI: {norm_doi}"
    title_norm = normalize_title(raw_title)

    existing: LibraryRecord | None = None
    if norm_doi:
        existing = db.execute(
            select(LibraryRecord).where(doi_matches(norm_doi, db))
        ).scalar_one_or_none()

    incoming_year: int | None = data.get("year")
    incoming_authors: list[str] = [
        str(a).strip() for a in (data.get("authors") or []) if str(a).strip()
    ]
    incoming_venue: str | None = (
        str(data["venue"]).strip() if data.get("venue") else None
    )
    incoming_abstract: str | None = (
        str(data["abstract"]).strip() if data.get("abstract") else None
    )
    incoming_citations: int = max(0, int(data.get("citations") or 0))
    incoming_is_oa: bool = bool(data.get("is_open_access", False))
    incoming_oa_url: str | None = (
        str(data["oa_url"]).strip() if data.get("oa_url") else None
    )

    if existing is not None:
        meta = dict(existing.metadata_sources or {})

        if raw_title and raw_title != existing.title and not raw_title.startswith("DOI: "):
            if existing.title and not existing.title.startswith("DOI: "):
                _record_conflict(
                    meta, field="title", old=existing.title, new=raw_title, source=source_label
                )
            else:
                existing.title = raw_title
                existing.title_norm = title_norm

        if incoming_year is not None and incoming_year != existing.year:
            if existing.year is not None:
                _record_conflict(
                    meta, field="year", old=existing.year, new=incoming_year, source=source_label
                )
            else:
                existing.year = incoming_year

        if incoming_venue and incoming_venue != existing.venue:
            if existing.venue:
                _record_conflict(
                    meta, field="venue", old=existing.venue, new=incoming_venue, source=source_label
                )
            else:
                existing.venue = incoming_venue

        if incoming_abstract and incoming_abstract != existing.abstract:
            if existing.abstract:
                _record_conflict(
                    meta,
                    field="abstract",
                    old=existing.abstract,
                    new=incoming_abstract,
                    source=source_label,
                )
            else:
                existing.abstract = incoming_abstract

        if incoming_authors:
            merged_authors = list(existing.authors or [])
            seen = set(merged_authors)
            for a in incoming_authors:
                if a not in seen:
                    seen.add(a)
                    merged_authors.append(a)
            existing.authors = merged_authors

        if incoming_citations > existing.citations:
            existing.citations = incoming_citations

        if incoming_is_oa and not existing.is_open_access:
            existing.is_open_access = True
        if incoming_oa_url and not existing.oa_url:
            existing.oa_url = incoming_oa_url

        if data.get("extra_columns"):
            meta.setdefault("extra_columns", {})
            if isinstance(meta["extra_columns"], dict):
                meta["extra_columns"].update(data["extra_columns"])

        if data.get("notes") or data.get("legacy_decision"):
            import_notes = list(meta.get("import_notes") or [])
            import_notes.append(
                {
                    "source": source_label,
                    "notes": data.get("notes"),
                    "legacy_decision": data.get("legacy_decision"),
                }
            )
            meta["import_notes"] = import_notes

        existing.metadata_sources = meta
        existing.updated_at = utcnow()
        db.flush()
        return existing, False

    meta_new: dict[str, Any] = {"sources": [source_label]}
    if data.get("extra_columns"):
        meta_new["extra_columns"] = dict(data["extra_columns"])
    if data.get("notes") or data.get("legacy_decision"):
        meta_new["import_notes"] = [
            {
                "source": source_label,
                "notes": data.get("notes"),
                "legacy_decision": data.get("legacy_decision"),
            }
        ]

    record = LibraryRecord(
        doi=norm_doi,
        title=raw_title or "Untitled Paper",
        title_norm=title_norm or "untitled paper",
        year=incoming_year,
        authors=incoming_authors,
        venue=incoming_venue,
        abstract=incoming_abstract,
        citations=incoming_citations,
        is_open_access=incoming_is_oa,
        oa_url=incoming_oa_url,
        alternate_dois=[],
        metadata_sources=meta_new,
    )
    db.add(record)
    db.flush()
    return record, True


async def _fetch_openalex_work(
    doi: str,
    settings: Settings,
    client: httpx.AsyncClient,
) -> dict[str, Any] | None:
    url = f"https://api.openalex.org/works/https://doi.org/{doi}"
    params: dict[str, Any] = {}
    if settings.openalex_email and settings.openalex_email.strip():
        params["mailto"] = settings.openalex_email.strip()

    resp = await request_with_retry(
        client,
        "GET",
        url,
        source="openalex",
        params=params or None,
        max_retries=1,
        base_delay=0.25,
    )
    work = resp.json()
    if not isinstance(work, dict):
        return None

    title = work.get("title") or work.get("display_name")
    authors: list[str] = []
    for auth in work.get("authorships") or []:
        if isinstance(auth, dict):
            author_obj = auth.get("author") or {}
            if isinstance(author_obj, dict) and author_obj.get("display_name"):
                authors.append(str(author_obj["display_name"]))

    venue: str | None = None
    primary_loc = work.get("primary_location")
    if isinstance(primary_loc, dict):
        src = primary_loc.get("source")
        if isinstance(src, dict) and src.get("display_name"):
            venue = str(src["display_name"])

    oa_raw = work.get("open_access")
    oa_obj: dict[str, Any] = oa_raw if isinstance(oa_raw, dict) else {}
    best_oa_raw = work.get("best_oa_location")
    best_oa: dict[str, Any] = best_oa_raw if isinstance(best_oa_raw, dict) else {}
    is_oa = bool(oa_obj.get("is_oa")) or bool(best_oa)
    oa_url = best_oa.get("pdf_url") or oa_obj.get("oa_url")

    inv_idx = work.get("abstract_inverted_index")
    abstract = reconstruct_abstract(inv_idx) if isinstance(inv_idx, dict) else None
    year = int(work["publication_year"]) if isinstance(work.get("publication_year"), int) else None
    citations = int(work["cited_by_count"]) if isinstance(work.get("cited_by_count"), int) else 0

    return {
        "source": "openalex",
        "title": str(title) if title else None,
        "year": year,
        "authors": authors,
        "venue": venue,
        "abstract": abstract,
        "citations": citations,
        "is_open_access": is_oa,
        "oa_url": str(oa_url) if oa_url else None,
    }


async def _fetch_s2_work(
    doi: str,
    settings: Settings,
    client: httpx.AsyncClient,
) -> dict[str, Any] | None:
    url = f"https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}"
    params = {
        "fields": "paperId,title,abstract,year,citationCount,isOpenAccess,openAccessPdf,venue,authors"
    }
    headers: dict[str, str] = {}
    if settings.semantic_scholar_api_key and settings.semantic_scholar_api_key.strip():
        headers["x-api-key"] = settings.semantic_scholar_api_key.strip()

    resp = await request_with_retry(
        client,
        "GET",
        url,
        source="semantic_scholar",
        params=params,
        headers=headers or None,
        max_retries=1,
        base_delay=0.25,
    )
    item = resp.json()
    if not isinstance(item, dict):
        return None

    authors: list[str] = []
    for a in item.get("authors") or []:
        if isinstance(a, dict) and a.get("name"):
            authors.append(str(a["name"]))

    oa_pdf_raw = item.get("openAccessPdf")
    oa_pdf: dict[str, Any] = oa_pdf_raw if isinstance(oa_pdf_raw, dict) else {}
    oa_url = str(oa_pdf["url"]) if oa_pdf.get("url") else None
    is_oa = bool(item.get("isOpenAccess")) or bool(oa_url)

    return {
        "source": "semantic_scholar",
        "title": str(item["title"]) if item.get("title") else None,
        "year": int(item["year"]) if isinstance(item.get("year"), int) else None,
        "authors": authors,
        "venue": str(item["venue"]) if item.get("venue") else None,
        "abstract": str(item["abstract"]) if item.get("abstract") else None,
        "citations": int(item["citationCount"]) if isinstance(item.get("citationCount"), int) else 0,
        "is_open_access": is_oa,
        "oa_url": oa_url,
    }


async def enrich_from_openalex_async(
    doi: str,
    settings: Settings,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any] | None:
    """Fetch enrichment metadata for a DOI from OpenAlex with Semantic Scholar fallback."""
    norm_doi = normalize_doi(doi)
    if not norm_doi:
        return None

    owns_client = client is None
    resolved_client = client or httpx.AsyncClient(timeout=10.0)
    errors: list[str] = []

    try:
        try:
            oa_data = await _fetch_openalex_work(norm_doi, settings, resolved_client)
            if oa_data is not None:
                return oa_data
        except (SourceRequestError, SourceBlockedError, httpx.HTTPError, ValueError) as exc:
            errors.append(f"OpenAlex: {exc}")

        try:
            s2_data = await _fetch_s2_work(norm_doi, settings, resolved_client)
            if s2_data is not None:
                return s2_data
        except (SourceRequestError, SourceBlockedError, httpx.HTTPError, ValueError) as exc:
            errors.append(f"SemanticScholar: {exc}")

        if errors:
            return {"enrichment_error": "; ".join(errors)}
        return None
    finally:
        if owns_client:
            await resolved_client.aclose()


def _apply_enrichment_to_record(record: LibraryRecord, data: dict[str, Any] | None) -> bool:
    """Apply fetched enrichment dict onto `record`. Returns True if an error was recorded."""
    if not data:
        return False

    meta = dict(record.metadata_sources or {})
    if "enrichment_error" in data:
        meta["enrichment_error"] = data["enrichment_error"]
        record.metadata_sources = meta
        return True

    if data.get("title") and (not record.title or record.title.startswith("DOI: ") or record.title == "Placeholder"):
        record.title = str(data["title"])
        record.title_norm = normalize_title(record.title)
    if record.year is None and data.get("year") is not None:
        record.year = int(data["year"])
    if not record.authors and data.get("authors"):
        record.authors = list(data["authors"])
    if not record.venue and data.get("venue"):
        record.venue = str(data["venue"])
    if not record.abstract and data.get("abstract"):
        record.abstract = str(data["abstract"])
    if isinstance(data.get("citations"), int) and data["citations"] > record.citations:
        record.citations = data["citations"]
    if data.get("is_open_access") and not record.is_open_access:
        record.is_open_access = True
    if not record.oa_url and data.get("oa_url"):
        record.oa_url = str(data["oa_url"])

    meta["enriched_from"] = data.get("source", "openalex")
    meta.pop("enrichment_error", None)
    record.metadata_sources = meta
    record.updated_at = utcnow()
    return False


def enrich_from_openalex(
    db: Session,
    record: LibraryRecord,
    client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> LibraryRecord:
    """Synchronous enrichment wrapper for `LibraryRecord` with graceful fallback."""
    if not record.doi:
        return record

    resolved_settings = settings or Settings()

    async def _run() -> dict[str, Any] | None:
        return await enrich_from_openalex_async(record.doi or "", resolved_settings, client=client)

    try:
        asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            data = pool.submit(asyncio.run, _run()).result()
    except RuntimeError:
        data = asyncio.run(_run())

    _apply_enrichment_to_record(record, data)
    db.commit()
    db.refresh(record)
    return record


def _parse_row_to_record_data(
    row: dict[str, Any],
    column_mapping: dict[str, str],
    row_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged_row = dict(row)
    if row_override:
        merged_row.update(row_override)

    record_data: dict[str, Any] = {}
    extra_columns: dict[str, Any] = {}

    for col_name, raw_val in merged_row.items():
        val_str = unescape_formula(str(raw_val or "")).strip()
        if not val_str:
            continue

        target_field = column_mapping.get(col_name)
        if not target_field:
            extra_columns[col_name] = val_str
            continue

        if target_field == "year":
            try:
                record_data["year"] = int(float(val_str))
            except (ValueError, TypeError):
                record_data["year"] = None
        elif target_field == "citations":
            try:
                record_data["citations"] = max(0, int(float(val_str)))
            except (ValueError, TypeError):
                record_data["citations"] = 0
        elif target_field == "authors":
            sep = ";" if ";" in val_str else ","
            record_data["authors"] = [a.strip() for a in val_str.split(sep) if a.strip()]
        else:
            record_data[target_field] = val_str

    if row_override:
        for direct_field in ("title", "doi", "year", "authors", "venue", "abstract", "citations"):
            if direct_field in row_override and row_override[direct_field] is not None:
                record_data[direct_field] = row_override[direct_field]

    if extra_columns:
        record_data["extra_columns"] = extra_columns

    return record_data


def _ensure_project_link(
    db: Session,
    project_id: int,
    record: LibraryRecord,
    batch_id: int,
) -> None:
    now = utcnow()
    existing_link = db.execute(
        select(ProjectPaperLink).where(
            ProjectPaperLink.project_id == project_id,
            ProjectPaperLink.library_record_id == record.id,
        )
    ).scalar_one_or_none()

    if existing_link is not None:
        ensure_paper_for_link(db, existing_link, record)
        prov = list(existing_link.provenance_json or [])
        entry = {"origin": "import", "batch_id": batch_id}
        if not any(
            item.get("origin") == "import" and item.get("batch_id") == batch_id
            for item in prov
        ):
            prov.append({**entry, "encountered_at": now.isoformat()})
            existing_link.provenance_json = prov
        if existing_link.deleted_at is not None:
            # Keep prior soft-delete or restore? Only link active imports if deleted? BR-PL-07: don't overwrite active screening
            pass
        return

    versions = db.execute(
        select(LibraryPdfVersion)
        .where(LibraryPdfVersion.library_record_id == record.id)
        .order_by(LibraryPdfVersion.version.desc())
    ).scalars().all()
    latest_pdf_id = next((version.id for version in versions
                          if pdf_is_available(version.file_path, session_data_dir(db))), None)

    link = ProjectPaperLink(
        project_id=project_id,
        library_record_id=record.id,
        screening_status="pending",
        pdf_version_id=latest_pdf_id,
        source_origin="import",
        provenance_json=[{"origin": "import", "batch_id": batch_id, "added_at": now.isoformat()}],
    )
    db.add(link)
    db.flush()
    ensure_paper_for_link(db, link, record)


async def _process_import_rows(
    batch_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    row_overrides: dict[int, dict[str, Any]] | None,
    client: httpx.AsyncClient | None,
) -> None:
    with session_factory() as db:
        db.info["data_dir"] = settings.data_dir
        batch = db.get(ImportBatch, batch_id)
        if batch is None or not batch.source_file_path:
            return

        try:
            with materialize_file(batch.source_file_path, settings, suffix=Path(batch.filename).suffix) as source_path:
                rows, _headers, parse_errors = parse_csv(source_path, source_filename=batch.filename)
        except Exception:
            batch.status = "failed"
            batch.finished_at = utcnow()
            batch.error_details = [{"row": 0, "error": "Persisted CSV file missing"}]
            db.commit()
            return

        if parse_errors:
            batch.status = "failed"
            batch.finished_at = utcnow()
            batch.error_details = [{"row": 0, "error": err} for err in parse_errors]
            batch.errors = len(parse_errors)
            db.commit()
            return

        batch.total_rows = len(rows)
        db.commit()

        succeeded_set = set(int(r) for r in (batch.succeeded_rows or []))
        error_details = list(batch.error_details or [])
        had_enrichment_error = False
        column_mapping = dict(batch.column_mapping or {})
        saved_corrections = {item.row_number: dict(item.values) for item in db.execute(
            select(ImportRowCorrection).where(ImportRowCorrection.batch_id == batch_id)
        ).scalars().all()}

        for idx, row in enumerate(rows):
            row_num = idx + 1
            if row_num in succeeded_set:
                continue

            override = dict(saved_corrections.get(row_num, {}))
            if row_overrides and row_num in row_overrides:
                override.update(row_overrides[row_num])
            try:
                record_data = _parse_row_to_record_data(row, column_mapping, override)
                raw_doi = record_data.get("doi")
                norm_doi = normalize_doi(raw_doi) if raw_doi else None
                title = str(record_data.get("title") or "").strip()

                if not title and not norm_doi:
                    error_details.append({"row": row_num, "error": "Missing both title and DOI"})
                    batch.errors += 1
                    batch.processed_rows += 1
                    batch.error_details = list(error_details)
                    db.commit()
                    continue

                if raw_doi and not validate_doi(str(raw_doi)):
                    error_details.append(
                        {"row": row_num, "error": f"Invalid DOI format: {raw_doi}"}
                    )
                    batch.errors += 1
                    batch.processed_rows += 1
                    batch.error_details = list(error_details)
                    db.commit()
                    continue

                record_data["doi"] = norm_doi

                if batch.enrich and norm_doi:
                    enrichment_data = await enrich_from_openalex_async(
                        norm_doi, settings, client=client
                    )
                    if enrichment_data:
                        if "enrichment_error" in enrichment_data:
                            had_enrichment_error = True
                            record_data.setdefault("extra_columns", {})
                        else:
                            for k in ("title", "year", "authors", "venue", "abstract", "citations", "is_open_access", "oa_url"):
                                if not record_data.get(k) and enrichment_data.get(k) is not None:
                                    record_data[k] = enrichment_data[k]

                # Serialize the read-and-create step across SQLite writers.  This
                # also starts a real outer transaction before any savepoints.
                begin_sqlite_write(db)
                record, is_new = create_or_update_library_record(
                    db,
                    record_data,
                    source_label=f"import_batch:{batch.id}",
                )
                metadata = dict(record.metadata_sources or {})
                import_rows = list(metadata.get("import_rows") or [])
                import_rows.append({
                    "batch_id": batch.id, "row": row_num,
                    "values": {key: unescape_formula(str(value)) for key, value in row.items()},
                    "corrections": dict(override or {}),
                    "status": "created" if is_new else "matched",
                })
                metadata["import_rows"] = import_rows
                record.metadata_sources = metadata

                if batch.enrich and norm_doi and enrichment_data and "enrichment_error" in enrichment_data:
                    meta = dict(record.metadata_sources or {})
                    meta["enrichment_error"] = enrichment_data["enrichment_error"]
                    record.metadata_sources = meta

                if batch.add_to_project:
                    _ensure_project_link(db, batch.project_id, record, batch.id)

                batch.succeeded_rows = sorted(succeeded_set | {row_num})
                if is_new:
                    batch.new_records += 1
                else:
                    batch.matched_records += 1
                batch.processed_rows += 1
                db.commit()
                succeeded_set.add(row_num)

            except Exception as exc:
                db.rollback()
                # Reload batch after rollback
                batch = db.get(ImportBatch, batch_id)
                if batch is None:
                    return
                error_details.append({"row": row_num, "error": str(exc)})
                batch.errors += 1
                batch.processed_rows += 1
                batch.error_details = list(error_details)
                db.commit()

        # Finalize batch status
        if batch.errors > 0 and (batch.new_records + batch.matched_records) == 0:
            batch.status = "failed"
        elif batch.errors > 0 or had_enrichment_error:
            batch.status = "partial"
        else:
            batch.status = "done"

        batch.finished_at = utcnow()
        db.commit()


async def execute_import_batch(
    batch_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    row_overrides: dict[int, dict[str, Any]] | None = None,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = IMPORT_TIMEOUT_SECONDS,
) -> None:
    """Run an import batch with timeout protection (marking `partial` on timeout)."""
    with session_factory() as db:
        batch = db.get(ImportBatch, batch_id)
        if batch is None:
            return
        batch.status = "running"
        batch.started_at = utcnow()
        db.commit()

    try:
        await asyncio.wait_for(
            _process_import_rows(
                batch_id=batch_id,
                session_factory=session_factory,
                settings=settings,
                row_overrides=row_overrides,
                client=client,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        with session_factory() as db:
            batch = db.get(ImportBatch, batch_id)
            if batch is not None:
                batch.status = "partial"
                batch.finished_at = utcnow()
                details = list(batch.error_details or [])
                details.append(
                    {
                        "row": 0,
                        "error": f"Import timed out after {int(timeout_seconds)} seconds; committed processed rows.",
                    }
                )
                batch.error_details = details
                db.commit()
    except Exception as exc:
        logger.error("Import batch %s failed unexpectedly: %s", batch_id, exc, exc_info=True)
        with session_factory() as db:
            batch = db.get(ImportBatch, batch_id)
            if batch is not None:
                batch.status = "failed"
                batch.finished_at = utcnow()
                details = list(batch.error_details or [])
                details.append({"row": 0, "error": str(exc)})
                batch.error_details = details
                db.commit()
