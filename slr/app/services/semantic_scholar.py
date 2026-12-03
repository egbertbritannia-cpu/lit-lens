from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from app.config import Settings
from app.services.boolean_ast import parse_boolean_query, to_s2
from app.services.http_retry import SourceRequestError, request_with_retry
from app.services.interfaces import PageBatch, SourceSearchParams
from app.services.normalize import PaperCandidate

S2_BULK_URL = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
_S2_FIELDS = (
    "paperId,externalIds,title,abstract,year,citationCount,"
    "isOpenAccess,openAccessPdf,venue,authors"
)


class SemanticScholarClient:
    source_name: Literal["openalex", "semantic_scholar"] = "semantic_scholar"

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        per_page: int = 100,
        min_interval_sec: float = 1.05,
        base_delay: float = 0.5,
    ) -> None:
        self._settings = settings
        self._external_client = client
        self._per_page = min(max(1, per_page), 1000)
        self._min_interval_sec = min_interval_sec
        self._base_delay = base_delay
        self._last_call_ts: float = 0.0

    async def _pace(self) -> None:
        if self._min_interval_sec <= 0:
            return
        now = asyncio.get_running_loop().time()
        elapsed = now - self._last_call_ts
        if self._last_call_ts > 0 and elapsed < self._min_interval_sec:
            await asyncio.sleep(self._min_interval_sec - elapsed)
        self._last_call_ts = asyncio.get_running_loop().time()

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

    def _parse_item(self, item: dict[str, Any]) -> PaperCandidate | None:
        paper_id = item.get("paperId")
        title = item.get("title")
        if not paper_id or not title:
            return None

        ext_raw = item.get("externalIds")
        ext_ids: dict[str, Any] = ext_raw if isinstance(ext_raw, dict) else {}
        doi = str(ext_ids["DOI"]) if ext_ids.get("DOI") else None

        authors: list[str] = []
        for a in item.get("authors") or []:
            if isinstance(a, dict) and a.get("name"):
                authors.append(str(a["name"]))

        oa_pdf_raw = item.get("openAccessPdf")
        oa_pdf: dict[str, Any] = oa_pdf_raw if isinstance(oa_pdf_raw, dict) else {}
        oa_url = str(oa_pdf["url"]) if oa_pdf.get("url") else None
        is_oa = bool(item.get("isOpenAccess")) or bool(oa_url)

        year_raw = item.get("year")
        year = int(year_raw) if isinstance(year_raw, int) else None
        cites_raw = item.get("citationCount")
        citations = int(cites_raw) if isinstance(cites_raw, int) else 0

        raw_summary = {
            "paperId": paper_id,
            "doi": doi,
            "year": year,
            "citationCount": citations,
        }

        return PaperCandidate(
            source="semantic_scholar",
            source_id=str(paper_id),
            doi=doi,
            title=str(title),
            year=year,
            authors=authors,
            venue=str(item["venue"]) if item.get("venue") else None,
            abstract=str(item["abstract"]) if item.get("abstract") else None,
            citations=citations,
            is_open_access=is_oa,
            oa_url=oa_url,
            raw=raw_summary,
        )

    async def search(self, params: SourceSearchParams) -> AsyncIterator[PageBatch]:
        s2_query = to_s2(parse_boolean_query(params.boolean_query))
        hard_cap = params.max_results or self._settings.scrape_hard_safety_cap

        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=20.0)

        headers: dict[str, str] = {}
        if (
            self._settings.semantic_scholar_api_key
            and self._settings.semantic_scholar_api_key.strip()
        ):
            headers["x-api-key"] = self._settings.semantic_scholar_api_key.strip()

        token: str | None = None
        fetched_total = 0
        first_page = True

        try:
            while (first_page or token is not None) and fetched_total < hard_cap:
                first_page = False
                await self._pace()

                req_params: dict[str, Any] = {
                    "query": s2_query,
                    "fields": _S2_FIELDS,
                    "limit": min(self._per_page, hard_cap - fetched_total),
                }
                if params.year_from is not None and params.year_to is not None:
                    req_params["year"] = f"{params.year_from}-{params.year_to}"
                elif params.year_from is not None:
                    req_params["year"] = f"{params.year_from}-"
                elif params.year_to is not None:
                    req_params["year"] = f"-{params.year_to}"
                if params.min_citations > 0:
                    req_params["minCitationCount"] = params.min_citations
                if params.only_open_access:
                    req_params["openAccessPdf"] = ""
                if token is not None:
                    req_params["token"] = token

                resp = await request_with_retry(
                    client,
                    "GET",
                    S2_BULK_URL,
                    source="semantic_scholar",
                    params=req_params,
                    headers=headers,
                    base_delay=self._base_delay,
                )
                try:
                    payload = resp.json()
                except ValueError as exc:
                    raise SourceRequestError(
                        "semantic_scholar", f"Semantic Scholar trả JSON không hợp lệ: {exc}"
                    ) from exc

                if not isinstance(payload, dict):
                    raise SourceRequestError(
                        "semantic_scholar", "Semantic Scholar trả định dạng JSON không mong đợi."
                    )

                items = payload.get("data")
                if not isinstance(items, list):
                    raise SourceRequestError("semantic_scholar", "Semantic Scholar thiếu mảng data.")

                total_available = (
                    int(payload["total"]) if isinstance(payload.get("total"), int) else None
                )
                next_token_raw = payload.get("token")
                next_token = str(next_token_raw) if next_token_raw else None

                remaining = hard_cap - fetched_total
                batch_candidates: list[PaperCandidate] = []
                filtered_out = 0
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    cand = self._parse_item(item)
                    if cand is None:
                        continue
                    if not self._matches_filters(cand, params):
                        filtered_out += 1
                        continue
                    batch_candidates.append(cand)

                fetched_total += len(items)
                if len(batch_candidates) > remaining:
                    batch_candidates = batch_candidates[:remaining]

                truncated = False
                if fetched_total >= hard_cap and next_token is not None:
                    truncated = True
                if params.max_results is not None and total_available is not None and total_available > params.max_results:
                    truncated = True

                yield PageBatch(
                    source="semantic_scholar",
                    candidates=batch_candidates,
                    fetched_count=len(items),
                    total_available=total_available,
                    truncated=truncated,
                    api_version="s2-graph-v1-bulk",
                    called_at=datetime.now(UTC).isoformat(),
                    filtered_out_count=filtered_out,
                )

                if not items:
                    break
                token = next_token
        finally:
            if owns_client:
                await client.aclose()
