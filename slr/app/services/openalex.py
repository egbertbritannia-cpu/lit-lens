from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from app.config import Settings
from app.services.boolean_ast import parse_boolean_query, to_openalex
from app.services.http_retry import SourceRequestError, request_with_retry
from app.services.interfaces import PageBatch, SourceSearchParams
from app.services.normalize import PaperCandidate, reconstruct_abstract

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
_SELECT_FIELDS = (
    "id,doi,title,display_name,publication_year,cited_by_count,"
    "authorships,primary_location,open_access,best_oa_location,abstract_inverted_index"
)


class OpenAlexClient:
    source_name: Literal["openalex", "semantic_scholar"] = "openalex"

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        per_page: int = 100,
        base_delay: float = 0.5,
    ) -> None:
        self._settings = settings
        self._external_client = client
        self._per_page = min(max(1, per_page), 200)
        self._base_delay = base_delay

    def _build_filter(self, params: SourceSearchParams) -> str | None:
        parts: list[str] = []
        if params.year_from is not None and params.year_to is not None:
            parts.append(f"publication_year:{params.year_from}-{params.year_to}")
        elif params.year_from is not None:
            parts.append(f"publication_year:>{params.year_from - 1}")
        elif params.year_to is not None:
            parts.append(f"publication_year:<{params.year_to + 1}")
        if params.min_citations > 0:
            parts.append(f"cited_by_count:>{params.min_citations - 1}")
        if params.only_open_access:
            parts.append("is_oa:true")
        return ",".join(parts) if parts else None

    def _matches_filters(self, cand: PaperCandidate, params: SourceSearchParams) -> bool:
        if params.year_from is not None and (cand.year is None or cand.year < params.year_from):
            return False
        if params.year_to is not None and (cand.year is None or cand.year > params.year_to):
            return False
        if cand.citations < params.min_citations:
            return False
        if params.only_open_access and not cand.is_open_access:
            return False
        return True

    def _parse_work(self, work: dict[str, Any]) -> PaperCandidate | None:
        raw_id = work.get("id")
        title = work.get("title") or work.get("display_name")
        if not raw_id or not title:
            return None
        source_id = str(raw_id).rsplit("/", 1)[-1]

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
        oa_url_raw = best_oa.get("pdf_url") or oa_obj.get("oa_url")
        oa_url = str(oa_url_raw) if oa_url_raw else None

        inv_idx = work.get("abstract_inverted_index")
        abstract = reconstruct_abstract(inv_idx) if isinstance(inv_idx, dict) else None

        year_raw = work.get("publication_year")
        year = int(year_raw) if isinstance(year_raw, int) else None
        cites_raw = work.get("cited_by_count")
        citations = int(cites_raw) if isinstance(cites_raw, int) else 0

        raw_summary: dict[str, Any] = {
            "id": raw_id,
            "doi": work.get("doi"),
            "publication_year": year,
            "cited_by_count": citations,
        }

        return PaperCandidate(
            source="openalex",
            source_id=source_id,
            doi=str(work["doi"]) if work.get("doi") else None,
            title=str(title),
            year=year,
            authors=authors,
            venue=venue,
            abstract=abstract,
            citations=citations,
            is_open_access=is_oa,
            oa_url=oa_url,
            raw=raw_summary,
        )

    async def search(self, params: SourceSearchParams) -> AsyncIterator[PageBatch]:
        oa_query = to_openalex(parse_boolean_query(params.boolean_query))
        filter_str = self._build_filter(params)
        hard_cap = params.max_results or self._settings.scrape_hard_safety_cap

        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=20.0)

        cursor: str | None = "*"
        fetched_total = 0
        try:
            while cursor is not None and fetched_total < hard_cap:
                remaining = hard_cap - fetched_total
                req_params: dict[str, Any] = {
                    "search": oa_query,
                    "per-page": min(self._per_page, remaining),
                    "cursor": cursor,
                    "select": _SELECT_FIELDS,
                }
                if filter_str:
                    req_params["filter"] = filter_str
                if self._settings.openalex_email and self._settings.openalex_email.strip():
                    req_params["mailto"] = self._settings.openalex_email.strip()

                resp = await request_with_retry(
                    client,
                    "GET",
                    OPENALEX_WORKS_URL,
                    source="openalex",
                    params=req_params,
                    base_delay=self._base_delay,
                )
                try:
                    payload = resp.json()
                except ValueError as exc:
                    raise SourceRequestError("openalex", f"OpenAlex trả JSON không hợp lệ: {exc}") from exc

                if not isinstance(payload, dict):
                    raise SourceRequestError("openalex", "OpenAlex trả định dạng JSON không mong đợi.")

                meta_raw = payload.get("meta")
                meta: dict[str, Any] = meta_raw if isinstance(meta_raw, dict) else {}
                results = payload.get("results")
                if not isinstance(results, list):
                    raise SourceRequestError("openalex", "OpenAlex thiếu mảng results.")

                count_raw = meta.get("count")
                total_available = int(count_raw) if isinstance(count_raw, int) else None
                next_cursor_raw = meta.get("next_cursor")
                next_cursor = str(next_cursor_raw) if next_cursor_raw else None

                batch_candidates: list[PaperCandidate] = []
                filtered_out = 0
                for item in results:
                    if not isinstance(item, dict):
                        continue
                    cand = self._parse_work(item)
                    if cand is None:
                        continue
                    if not self._matches_filters(cand, params):
                        filtered_out += 1
                        continue
                    batch_candidates.append(cand)

                fetched_total += len(results)
                if len(batch_candidates) > remaining:
                    batch_candidates = batch_candidates[:remaining]

                truncated = False
                if fetched_total >= hard_cap and next_cursor is not None:
                    truncated = True
                if params.max_results is not None and total_available is not None and total_available > params.max_results:
                    truncated = True

                yield PageBatch(
                    source="openalex",
                    candidates=batch_candidates,
                    fetched_count=len(results),
                    total_available=total_available,
                    truncated=truncated,
                    api_version="openalex-v1",
                    called_at=datetime.now(UTC).isoformat(),
                    filtered_out_count=filtered_out,
                )

                if not results:
                    break
                cursor = next_cursor
        finally:
            if owns_client:
                await client.aclose()
