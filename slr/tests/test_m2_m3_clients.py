from __future__ import annotations

import httpx
import pytest
import respx

from app.config import Settings
from app.services.http_retry import SourceBlockedError, SourceRequestError
from app.services.interfaces import SourceSearchParams
from app.services.openalex import OPENALEX_WORKS_URL, OpenAlexClient
from app.services.semantic_scholar import S2_BULK_URL, SemanticScholarClient


@pytest.mark.asyncio
async def test_openalex_cursor_pagination_and_unlimited_safety_cap(
    test_settings: Settings,
) -> None:
    page1 = {
        "meta": {"count": 4, "next_cursor": "CUR_2"},
        "results": [
            {
                "id": f"https://openalex.org/W{i}",
                "doi": f"https://doi.org/10.1000/oa{i}",
                "title": f"Paper {i}",
                "publication_year": 2024,
                "cited_by_count": 10 + i,
                "authorships": [{"author": {"display_name": "Author A"}}],
                "open_access": {"is_oa": True, "oa_url": f"https://oa.org/{i}.pdf"},
                "best_oa_location": {"pdf_url": f"https://oa.org/{i}.pdf"},
                "abstract_inverted_index": {"AI": [0], "healthcare": [1]},
            }
            for i in range(1, 3)
        ],
    }
    page2 = {
        "meta": {"count": 4, "next_cursor": None},
        "results": [
            {
                "id": f"https://openalex.org/W{i}",
                "doi": f"https://doi.org/10.1000/oa{i}",
                "title": f"Paper {i}",
                "publication_year": 2025,
                "cited_by_count": 20 + i,
                "authorships": [],
                "open_access": {"is_oa": False},
                "abstract_inverted_index": None,
            }
            for i in range(3, 5)
        ],
    }

    with respx.mock(assert_all_called=True) as mock:
        mock.get(OPENALEX_WORKS_URL).mock(
            side_effect=[
                httpx.Response(200, json=page1),
                httpx.Response(200, json=page2),
            ]
        )
        client = OpenAlexClient(test_settings, per_page=2, base_delay=0.0)
        batches = [
            b
            async for b in client.search(
                SourceSearchParams(boolean_query='"machine learning" AND "healthcare"')
            )
        ]

    assert len(batches) == 2
    assert sum(len(b.candidates) for b in batches) == 4
    assert batches[0].candidates[0].abstract == "AI healthcare"
    assert batches[0].candidates[0].oa_url == "https://oa.org/1.pdf"
    assert batches[1].truncated is False

    # Test explicit max_results=3 truncation
    capped_page2 = {
        "meta": {"count": 10, "next_cursor": "CUR_3"},
        "results": [page2["results"][0]],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.get(OPENALEX_WORKS_URL).mock(
            side_effect=[
                httpx.Response(200, json=page1),
                httpx.Response(200, json=capped_page2),
            ]
        )
        client = OpenAlexClient(test_settings, per_page=2, base_delay=0.0)
        batches = [
            b
            async for b in client.search(
                SourceSearchParams(
                    boolean_query='"machine learning" AND "healthcare"',
                    max_results=3,
                )
            )
        ]
    assert sum(len(b.candidates) for b in batches) == 3
    assert batches[-1].truncated is True


@pytest.mark.asyncio
async def test_openalex_safety_cap_stops_infinite_cursor(test_settings: Settings) -> None:
    capped_settings = test_settings.model_copy(update={"scrape_hard_safety_cap": 2})
    page1 = {
        "meta": {"count": 500, "next_cursor": "CUR_NEXT"},
        "results": [
            {
                "id": f"https://openalex.org/W{i}",
                "title": f"Paper {i}",
                "publication_year": 2024,
                "cited_by_count": 5,
            }
            for i in range(1, 3)
        ],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.get(OPENALEX_WORKS_URL).mock(return_value=httpx.Response(200, json=page1))
        client = OpenAlexClient(capped_settings, per_page=2, base_delay=0.0)
        batches = [
            b
            async for b in client.search(
                SourceSearchParams(boolean_query="sepsis", max_results=None)
            )
        ]
    assert len(batches) == 1
    assert batches[0].truncated is True


@pytest.mark.asyncio
async def test_semantic_scholar_429_respects_retry_after_and_raises_source_blocked(
    test_settings: Settings,
) -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(S2_BULK_URL).mock(
            return_value=httpx.Response(429, headers={"Retry-After": "0"})
        )
        client = SemanticScholarClient(
            test_settings, per_page=10, min_interval_sec=0.0, base_delay=0.0
        )
        with pytest.raises(SourceBlockedError) as exc_info:
            async for _ in client.search(SourceSearchParams(boolean_query="sepsis")):
                pass
        assert exc_info.value.source == "semantic_scholar"
        assert exc_info.value.status_code == 429


@pytest.mark.asyncio
async def test_clients_handle_5xx_and_malformed_json(test_settings: Settings) -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(OPENALEX_WORKS_URL).mock(
            return_value=httpx.Response(200, text="<html>not json</html>")
        )
        client = OpenAlexClient(test_settings, per_page=10, base_delay=0.0)
        with pytest.raises(SourceRequestError):
            async for _ in client.search(SourceSearchParams(boolean_query="sepsis")):
                pass

    with respx.mock(assert_all_called=True) as mock:
        mock.get(S2_BULK_URL).mock(return_value=httpx.Response(503))
        s2_client = SemanticScholarClient(
            test_settings, per_page=10, min_interval_sec=0.0, base_delay=0.0
        )
        with pytest.raises(SourceRequestError):
            async for _ in s2_client.search(SourceSearchParams(boolean_query="sepsis")):
                pass
