"""CSV / plain DOI-list import parser for library records."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import chardet
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LibraryRecord
from app.services.normalize import normalize_doi
from app.services.normalize import normalize_title as _shared_normalize_title

logger = logging.getLogger(__name__)

# Regex for DOI validation (after normalization)
DOI_PATTERN = re.compile(r"^10\.\d{4,}/[^\s]+$")
_DOI_LINE_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?10\.\d{4,}/", re.IGNORECASE)


@dataclass
class ImportPreview:
    """Preview of import operation."""

    detected_headers: list[str] = field(default_factory=list)
    suggested_mapping: dict[str, str] = field(default_factory=dict)
    total_rows: int = 0
    new_records: int = 0
    matched_records: int = 0
    duplicate_suspects: int = 0
    errors: int = 0
    error_rows: list[dict[str, Any]] = field(default_factory=list)
    preview_rows: list[dict[str, Any]] = field(default_factory=list)


def detect_encoding(csv_path: Path) -> str:
    """Detect CSV file encoding (UTF-8 BOM, UTF-8, or chardet fallback)."""
    with open(csv_path, "rb") as f:
        raw_data = f.read(16384)

    if raw_data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"

    try:
        raw_data.decode("utf-8")
        # Distinguish pure ASCII vs UTF-8
        if raw_data.isascii():
            return "utf-8"
        return "utf-8"
    except UnicodeDecodeError:
        pass

    result = chardet.detect(raw_data)
    detected_encoding = result.get("encoding")
    if detected_encoding and "utf-8" in detected_encoding.lower():
        return "utf-8"
    return detected_encoding or "utf-8"


def escape_formula(value: str) -> str:
    """Escape potential CSV formula injection matching export.py rules."""
    if not value:
        return value
    if value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    stripped = value.lstrip(" \t\r\n")
    if stripped and stripped[0] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def unescape_formula(value: str) -> str:
    """Strip formula-escape quote added during parsing when reading clean values."""
    if value.startswith("'"):
        rest = value[1:]
        stripped = rest.lstrip(" \t\r\n")
        if rest[:1] in ("=", "+", "-", "@", "\t", "\r") or (
            stripped and stripped[0] in ("=", "+", "-", "@")
        ):
            return rest
    return value


def _looks_like_plain_doi_list(file_path: Path, encoding: str, source_filename: str | None = None) -> list[str] | None:
    """Detect headerless plain DOI-list files (.txt or single-column DOI lines)."""
    try:
        text = file_path.read_text(encoding=encoding, errors="replace")
    except Exception:
        return None

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None

    if Path(source_filename or file_path).suffix.lower() == ".txt":
        # Treat .txt with no comma header as DOI list if first line looks like a DOI or no commas
        if "," not in lines[0] or _DOI_LINE_PREFIX.match(lines[0]):
            return lines

    # For .csv without a header row where every non-empty line is a DOI
    if all("," not in ln and _DOI_LINE_PREFIX.match(ln) for ln in lines):
        return lines

    return None


def parse_csv(csv_path: Path, source_filename: str | None = None) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Parse CSV or plain DOI-list file with encoding detection and formula escaping."""
    encoding = detect_encoding(csv_path)
    errors: list[str] = []

    doi_lines = _looks_like_plain_doi_list(csv_path, encoding, source_filename)
    if doi_lines is not None:
        headers = ["DOI"]
        rows: list[dict[str, Any]] = [{"DOI": escape_formula(line)} for line in doi_lines]
        return rows, headers, errors

    try:
        df = pd.read_csv(csv_path, encoding=encoding, dtype=str, keep_default_na=False)

        for col in df.columns:
            df[col] = df[col].map(lambda x: escape_formula(str(x)) if x != "" else "")

        raw_rows = df.to_dict("records")
        rows = [{str(k): v for k, v in row.items()} for row in raw_rows]
        headers = [str(col) for col in df.columns.tolist()]
        return rows, headers, errors
    except Exception as exc:
        errors.append(f"Failed to parse CSV: {exc}")
        return [], [], errors


def normalize_column_name(name: str) -> str:
    """Normalize column name for matching."""
    return name.lower().strip().replace("_", " ").replace("-", " ")


def map_columns(csv_headers: list[str]) -> dict[str, str]:
    """Map CSV column names to library record fields using exact + fuzzy matching."""
    field_patterns: dict[str, list[str]] = {
        "title": ["title", "paper title", "article title", "name", "tieu de"],
        "doi": ["doi", "doi/url", "digital object identifier"],
        "year": ["year", "publication year", "pub year", "date", "nam"],
        "authors": ["authors", "author", "author names", "contributors", "tac gia"],
        "abstract": ["abstract", "summary", "description", "tom tat"],
        "venue": ["venue", "journal", "publication", "source", "conference", "tap chi"],
        "citations": ["citations", "citation count", "cited by"],
        "notes": ["notes", "note", "comment", "comments", "ghi chu"],
        "legacy_decision": [
            "legacy decision",
            "decision",
            "screening decision",
            "screening status",
            "status",
        ],
    }

    mapping: dict[str, str] = {}
    used_fields: set[str] = set()

    for header in csv_headers:
        normalized = normalize_column_name(header)
        for field_name, patterns in field_patterns.items():
            if field_name in used_fields:
                continue
            for pattern in patterns:
                if normalize_column_name(pattern) == normalized:
                    mapping[header] = field_name
                    used_fields.add(field_name)
                    break
            if header in mapping:
                break

    for header in csv_headers:
        if header in mapping:
            continue
        normalized = normalize_column_name(header)
        best_match: str | None = None
        best_score = 0.0
        for field_name, patterns in field_patterns.items():
            if field_name in used_fields:
                continue
            for pattern in patterns:
                score = SequenceMatcher(
                    None,
                    normalized,
                    normalize_column_name(pattern),
                ).ratio()
                if score > best_score and score > 0.7:
                    best_score = score
                    best_match = field_name
        if best_match is not None:
            mapping[header] = best_match
            used_fields.add(best_match)

    return mapping


def validate_doi(doi: str | None) -> bool:
    """Validate DOI format."""
    if not doi:
        return False
    cleaned = unescape_formula(doi).strip()
    if not cleaned:
        return False
    norm = normalize_doi(cleaned)
    if not norm:
        return False
    return bool(DOI_PATTERN.match(norm))


def normalize_title(title: str) -> str:
    """Normalize title using shared normalization (NFKC, punctuation stripped)."""
    return _shared_normalize_title(title)


def preview_import(
    db: Session,
    csv_path: Path,
    column_mapping: dict[str, str] | None = None,
) -> ImportPreview:
    """Preview CSV/DOI import without mutating the database."""
    preview = ImportPreview()

    rows, headers, parse_errors = parse_csv(csv_path)
    preview.detected_headers = headers

    if parse_errors:
        preview.errors = len(parse_errors)
        preview.error_rows = [{"row": 0, "error": err} for err in parse_errors]
        return preview

    resolved_mapping = column_mapping if column_mapping is not None else map_columns(headers)
    preview.suggested_mapping = dict(resolved_mapping)
    preview.total_rows = len(rows)

    field_to_col = {v: k for k, v in resolved_mapping.items()}

    existing_dois: dict[str, LibraryRecord] = {}
    existing_titles: dict[str, LibraryRecord] = {}
    all_records = db.execute(select(LibraryRecord)).scalars().all()
    for rec in all_records:
        for record_doi in [rec.doi, *(rec.alternate_dois or [])]:
            norm_rec_doi = normalize_doi(record_doi)
            if norm_rec_doi:
                existing_dois[norm_rec_doi] = rec
        if rec.title_norm:
            existing_titles[rec.title_norm] = rec

    seen_dois: set[str] = set()
    seen_titles: list[tuple[str, str, int]] = []
    for idx, row in enumerate(rows):
        row_num = idx + 1
        try:
            doi: str | None = None
            title: str | None = None
            year: int | None = None

            if "doi" in field_to_col:
                raw_doi = str(row.get(field_to_col["doi"], "") or "").strip()
                raw_doi = unescape_formula(raw_doi).strip()
                if raw_doi:
                    doi = normalize_doi(raw_doi) or raw_doi

            if "title" in field_to_col:
                raw_title = str(row.get(field_to_col["title"], "") or "").strip()
                raw_title = unescape_formula(raw_title).strip()
                title = raw_title or None

            if "year" in field_to_col:
                raw_year = str(row.get(field_to_col["year"], "") or "").strip()
                if raw_year:
                    try:
                        year = int(float(raw_year))
                    except (ValueError, TypeError):
                        year = None

            if not title and not doi:
                err_msg = "Missing both title and DOI"
                preview.errors += 1
                preview.error_rows.append({"row": row_num, "error": err_msg})
                preview.preview_rows.append(
                    {
                        "row": row_num,
                        "title": None,
                        "doi": None,
                        "year": year,
                        "status": "error",
                        "error": err_msg,
                    }
                )
                continue

            if doi and not validate_doi(doi):
                err_msg = f"Invalid DOI format: {doi}"
                preview.errors += 1
                preview.error_rows.append({"row": row_num, "error": err_msg})
                preview.preview_rows.append(
                    {
                        "row": row_num,
                        "title": title,
                        "doi": doi,
                        "year": year,
                        "status": "error",
                        "error": err_msg,
                    }
                )
                continue

            status = "new"
            suspect_record_id: int | None = None
            suspect_row: int | None = None
            suspect_title: str | None = None
            similarity_score: float | None = None

            if doi and (doi in existing_dois or doi in seen_dois):
                status = "matched"
                preview.matched_records += 1
            elif title:
                title_norm = normalize_title(title)
                if title_norm in existing_titles:
                    status = "duplicate_suspect"
                    preview.duplicate_suspects += 1
                    suspect_record_id = existing_titles[title_norm].id
                    suspect_title = existing_titles[title_norm].title
                    similarity_score = 1.0
                else:
                    best_rec: LibraryRecord | None = None
                    best_sim = 0.0
                    for existing_title_norm, existing_rec in existing_titles.items():
                        similarity = SequenceMatcher(
                            None,
                            title_norm,
                            existing_title_norm,
                        ).ratio()
                        if similarity >= 0.75 and similarity > best_sim:
                            best_sim = similarity
                            best_rec = existing_rec
                    if best_rec is not None:
                        status = "duplicate_suspect"
                        preview.duplicate_suspects += 1
                        suspect_record_id = best_rec.id
                        suspect_title = best_rec.title
                        similarity_score = round(best_sim, 4)

            if status == "new" and title:
                normalized = normalize_title(title)
                best = max(
                    ((SequenceMatcher(None, normalized, prior_norm).ratio(), prior_title, prior_row)
                     for prior_norm, prior_title, prior_row in seen_titles),
                    default=(0.0, "", 0),
                    key=lambda item: item[0],
                )
                if best[0] >= 0.75:
                    status = "duplicate_suspect"
                    preview.duplicate_suspects += 1
                    similarity_score = round(best[0], 4)
                    suspect_title = best[1]
                    suspect_row = best[2]
            if status == "new":
                preview.new_records += 1
            if doi:
                seen_dois.add(doi)
            if title:
                seen_titles.append((normalize_title(title), title, row_num))
            preview.preview_rows.append(
                {
                    "row": row_num,
                    "title": title,
                    "doi": doi,
                    "year": year,
                    "status": status,
                    "suspect_record_id": suspect_record_id,
                        "suspect_row": suspect_row,
                    "suspect_title": suspect_title,
                    "similarity_score": similarity_score,
                }
            )
        except Exception as exc:
            err_msg = str(exc)
            preview.errors += 1
            preview.error_rows.append({"row": row_num, "error": err_msg})
            preview.preview_rows.append(
                {
                    "row": row_num,
                    "title": None,
                    "doi": None,
                    "year": None,
                    "status": "error",
                    "error": err_msg,
                }
            )

    return preview
