from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.schemas import ExpandQueryResponse, SchemaField
from app.services.normalize import PaperCandidate


@dataclass(slots=True)
class SourceSearchParams:
    boolean_query: str
    year_from: int | None = None
    year_to: int | None = None
    min_citations: int = 0
    only_open_access: bool = False
    max_results: int | None = None


@dataclass(slots=True)
class PageBatch:
    source: Literal["openalex", "semantic_scholar"]
    candidates: list[PaperCandidate]
    fetched_count: int
    total_available: int | None = None
    truncated: bool = False
    api_version: str = ""
    called_at: str = ""
    filtered_out_count: int = 0


class QueryExpander(Protocol):
    async def expand(self, keyword: str, language: str = "en") -> ExpandQueryResponse: ...


class AcademicSourceClient(Protocol):
    source_name: Literal["openalex", "semantic_scholar"]

    def search(self, params: SourceSearchParams) -> AsyncIterator[PageBatch]: ...


class PaperExtractor(Protocol):
    async def extract(
        self,
        markdown_text: str,
        schema_fields: list[SchemaField],
    ) -> dict[str, Any]: ...
