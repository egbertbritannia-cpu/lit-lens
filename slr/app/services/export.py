from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from typing import Any

from app.models import Paper

_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def escape_csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        text = " | ".join(str(v) for v in value)
    else:
        text = str(value)

    if not text:
        return ""

    stripped_leading = text.lstrip(" \t\r\n")
    if text[0] in _DANGEROUS_PREFIXES or (
        stripped_leading and stripped_leading[0] in ("=", "+", "-", "@")
    ):
        return "'" + text
    return text


def build_papers_csv(
    papers: Sequence[Paper],
    sources_by_paper: dict[int, list[str]],
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    headers = [
        "ID",
        "DOI",
        "Title",
        "Authors",
        "Year",
        "Venue",
        "Citations",
        "Open Access",
        "OA URL",
        "Screening Status",
        "Screening Reason",
        "Status",
        "Sources",
        "Possible Duplicate Of",
    ]
    writer.writerow([escape_csv_cell(h) for h in headers])
    for p in papers:
        row = [
            p.id,
            p.doi or "",
            p.title,
            p.authors,
            p.year if p.year is not None else "",
            p.venue or "",
            p.citations,
            "Yes" if p.is_open_access else "No",
            p.oa_url or "",
            p.screening_status,
            p.screening_reason or "",
            p.status,
            sources_by_paper.get(p.id, []),
            p.possible_duplicate_of if p.possible_duplicate_of is not None else "",
        ]
        writer.writerow([escape_csv_cell(cell) for cell in row])

    return ("\ufeff" + buf.getvalue()).encode("utf-8")
