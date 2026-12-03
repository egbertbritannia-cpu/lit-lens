from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(slots=True)
class PaperCandidate:
    source: Literal["openalex", "semantic_scholar"]
    source_id: str
    title: str
    doi: str | None = None
    year: int | None = None
    authors: list[str] = field(default_factory=list)
    venue: str | None = None
    abstract: str | None = None
    citations: int = 0
    is_open_access: bool = False
    oa_url: str | None = None
    raw: dict[str, Any] | None = None


def normalize_doi(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    cleaned = _DOI_PREFIX_RE.sub("", cleaned).strip()
    cleaned = cleaned.rstrip("./").strip().lower()
    return cleaned or None


def normalize_title(title: str | None) -> str:
    if not title:
        return ""
    text = unicodedata.normalize("NFKC", title).lower()
    text = text.replace("_", " ")
    text = _NON_ALNUM_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


def reconstruct_abstract(inv_index: dict[str, list[int]] | None) -> str | None:
    if not inv_index:
        return None
    positioned: list[tuple[int, str]] = []
    for token, positions in inv_index.items():
        if not positions:
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                positioned.append((pos, token))
    if not positioned:
        return None
    positioned.sort(key=lambda pair: pair[0])
    text = " ".join(tok for _, tok in positioned).strip()
    return text or None


def normalize_candidate(candidate: PaperCandidate) -> PaperCandidate:
    safe_title = (candidate.title or "").strip() or "Untitled Paper"
    safe_authors = [str(a).strip() for a in (candidate.authors or []) if str(a).strip()]
    safe_abstract = candidate.abstract.strip() if isinstance(candidate.abstract, str) else None
    if safe_abstract == "":
        safe_abstract = None
    safe_venue = candidate.venue.strip() if isinstance(candidate.venue, str) else None
    if safe_venue == "":
        safe_venue = None
    safe_oa_url = candidate.oa_url.strip() if isinstance(candidate.oa_url, str) else None
    if safe_oa_url == "":
        safe_oa_url = None
    safe_citations = max(0, int(candidate.citations or 0))
    return PaperCandidate(
        source=candidate.source,
        source_id=str(candidate.source_id),
        title=safe_title,
        doi=normalize_doi(candidate.doi),
        year=candidate.year,
        authors=safe_authors,
        venue=safe_venue,
        abstract=safe_abstract,
        citations=safe_citations,
        is_open_access=bool(candidate.is_open_access),
        oa_url=safe_oa_url,
        raw=candidate.raw,
    )
