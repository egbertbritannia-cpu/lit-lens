from __future__ import annotations

import time
from collections.abc import AsyncIterator

import httpx
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_db_engine, create_session_factory
from app.main import create_app
from app.models import SearchRun
from app.services.interfaces import PageBatch, SourceSearchParams
from app.services.normalize import PaperCandidate
from app.services.openalex import OPENALEX_WORKS_URL
from app.services.semantic_scholar import S2_BULK_URL


def _poll_run_done(client: TestClient, run_id: int, timeout_s: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/runs/{run_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("done", "partial", "failed", "cancelled"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Run {run_id} did not finish within {timeout_s}s")


def test_rerun_idempotent_n_new_zero(test_settings: Settings) -> None:
    oa_payload = {
        "meta": {"count": 2, "next_cursor": None},
        "results": [
            {
                "id": "https://openalex.org/W1",
                "doi": "https://doi.org/10.1000/p1",
                "title": "AI in ICU Sepsis",
                "publication_year": 2024,
                "cited_by_count": 50,
                "open_access": {"is_oa": True, "oa_url": "https://oa.org/p1.pdf"},
            },
            {
                "id": "https://openalex.org/W2",
                "doi": "https://doi.org/10.1000/p2",
                "title": "=SUM(A1) Formula Title Injection",
                "publication_year": 2025,
                "cited_by_count": 20,
                "open_access": {"is_oa": False},
            },
        ],
    }

    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        with respx.mock:
            respx.get(OPENALEX_WORKS_URL).mock(return_value=httpx.Response(200, json=oa_payload))

            r1 = client.post(
                f"/api/v1/projects/{pid}/runs",
                json={
                    "keyword": "sepsis",
                    "boolean_query": '"sepsis" AND "ICU"',
                    "sources": ["openalex"],
                },
            )
            assert r1.status_code == 202
            d1 = _poll_run_done(client, r1.json()["run_id"])
            assert d1["status"] == "done"
            assert d1["n_new"] == 2

            r2 = client.post(
                f"/api/v1/projects/{pid}/runs",
                json={
                    "keyword": "sepsis",
                    "boolean_query": '"sepsis" AND "ICU"',
                    "sources": ["openalex"],
                },
            )
            assert r2.status_code == 202
            d2 = _poll_run_done(client, r2.json()["run_id"])
            assert d2["status"] == "done"
            assert d2["n_new"] == 0
            assert d2["n_existing_skipped"] == 2

        papers_resp = client.get(f"/api/v1/projects/{pid}/papers")
        assert papers_resp.status_code == 200
        assert papers_resp.json()["total"] == 2
        library = client.get("/api/v1/library/search").json()
        assert library["total"] == 2
        assert {item["doi"] for item in library["items"]} == {"10.1000/p1", "10.1000/p2"}


def test_partial_status_when_semantic_scholar_blocked(test_settings: Settings) -> None:
    oa_payload = {
        "meta": {"count": 1, "next_cursor": None},
        "results": [
            {
                "id": "https://openalex.org/W99",
                "doi": "10.1000/oa99",
                "title": "OpenAlex Resilient Paper",
                "publication_year": 2024,
                "cited_by_count": 10,
            }
        ],
    }
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        with respx.mock:
            respx.get(OPENALEX_WORKS_URL).mock(return_value=httpx.Response(200, json=oa_payload))
            respx.get(S2_BULK_URL).mock(
                return_value=httpx.Response(429, headers={"Retry-After": "0"})
            )
            resp = client.post(
                f"/api/v1/projects/{pid}/runs",
                json={
                    "keyword": "sepsis",
                    "boolean_query": "sepsis",
                    "sources": ["openalex", "semantic_scholar"],
                },
            )
            assert resp.status_code == 202
            done = _poll_run_done(client, resp.json()["run_id"], timeout_s=10.0)
            assert done["status"] == "partial"
            assert "semantic_scholar" in (done["source_errors"] or {})
            assert done["n_new"] == 1


def test_concurrent_same_fingerprint_returns_409_conflict(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]

        # Seed an active queued run with matching fingerprint
        from app.schemas import CreateRunRequest
        from app.services.scrape_runner import compute_run_fingerprint

        req = CreateRunRequest(
            keyword="sepsis",
            boolean_query="sepsis",
            sources=["openalex"],
        )
        fp = compute_run_fingerprint(pid, req)
        engine = create_db_engine(test_settings.database_url)
        SessionLocal = create_session_factory(engine)
        with SessionLocal() as db:
            db.add(
                SearchRun(
                    project_id=pid,
                    status="running",
                    keyword="sepsis",
                    boolean_query="sepsis",
                    run_fingerprint=fp,
                    sources=["openalex"],
                )
            )
            db.commit()
        engine.dispose()

        conflict = client.post(
            f"/api/v1/projects/{pid}/runs",
            json={
                "keyword": "sepsis",
                "boolean_query": "sepsis",
                "sources": ["openalex"],
            },
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "RUN_ALREADY_ACTIVE"


def test_cancel_run_preserves_committed_papers(test_settings: Settings) -> None:
    app = create_app(test_settings)

    class TwoPageClient:
        source_name = "openalex"

        def __init__(self, test_client_ref: TestClient) -> None:
            self.test_client_ref = test_client_ref

        async def search(self, _params: SourceSearchParams) -> AsyncIterator[PageBatch]:
            yield PageBatch(
                source="openalex",
                candidates=[
                    PaperCandidate(
                        source="openalex",
                        source_id="W_cancel_1",
                        doi="10.1000/c1",
                        title="Committed Before Cancel",
                        year=2024,
                    )
                ],
                fetched_count=1,
            )
            # Trigger cancel directly in DB before second page
            engine = create_db_engine(test_settings.database_url)
            SessionLocal = create_session_factory(engine)
            with SessionLocal() as db:
                runs = db.query(SearchRun).all()
                for r in runs:
                    r.cancel_requested = True
                db.commit()
            engine.dispose()
            yield PageBatch(
                source="openalex",
                candidates=[
                    PaperCandidate(
                        source="openalex",
                        source_id="W_cancel_2",
                        doi="10.1000/c2",
                        title="Should Not Commit",
                        year=2024,
                    )
                ],
                fetched_count=1,
            )

    with TestClient(app) as client:
        app.state.source_client_factory = lambda _src, _s: TwoPageClient(client)
        pid = client.get("/api/v1/projects").json()[0]["id"]
        resp = client.post(
            f"/api/v1/projects/{pid}/runs",
            json={"keyword": "cancel", "boolean_query": "cancel", "sources": ["openalex"]},
        )
        assert resp.status_code == 202
        done = _poll_run_done(client, resp.json()["run_id"])
        assert done["status"] == "cancelled"
        papers = client.get(f"/api/v1/projects/{pid}/papers").json()
        assert papers["total"] == 1
        assert papers["items"][0]["doi"] == "10.1000/c1"


def test_soft_delete_restore_screening_and_csv_bom_formula_guard(
    test_settings: Settings,
) -> None:
    oa_payload = {
        "meta": {"count": 2, "next_cursor": None},
        "results": [
            {
                "id": "https://openalex.org/W10",
                "doi": "10.1000/s1",
                "title": "  +cmd|'/C calc'!A0",
                "publication_year": 2024,
                "cited_by_count": 30,
            },
            {
                "id": "https://openalex.org/W11",
                "doi": "10.1000/s2",
                "title": "Valid Clinical Study",
                "publication_year": 2025,
                "cited_by_count": 40,
            },
        ],
    }
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        with respx.mock:
            respx.get(OPENALEX_WORKS_URL).mock(return_value=httpx.Response(200, json=oa_payload))
            r = client.post(
                f"/api/v1/projects/{pid}/runs",
                json={"keyword": "clinical", "boolean_query": "clinical", "sources": ["openalex"]},
            )
            _poll_run_done(client, r.json()["run_id"])

        papers = client.get(f"/api/v1/projects/{pid}/papers").json()["items"]
        p1_id, p2_id = papers[0]["id"], papers[1]["id"]

        # Single screening update
        s1 = client.patch(
            f"/api/v1/projects/{pid}/papers/{p1_id}/screening",
            json={"screening_status": "exclude", "screening_reason": "Out of scope"},
        )
        assert s1.status_code == 200
        assert s1.json()["screening_status"] == "exclude"

        # Bulk screening update
        sb = client.post(
            f"/api/v1/projects/{pid}/papers/bulk-screening",
            json={"paper_ids": [p2_id], "screening_status": "include"},
        )
        assert sb.status_code == 200
        assert sb.json()["updated_count"] == 1

        listed = client.get(f"/api/v1/projects/{pid}/papers").json()
        assert listed["included_count"] == 1
        assert listed["excluded_count"] == 1
        assert listed["pending_count"] == 0

        # Soft delete & restore roundtrip
        del_resp = client.delete(f"/api/v1/projects/{pid}/papers/{p1_id}")
        assert del_resp.status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/papers").json()["total"] == 1

        res_resp = client.post(f"/api/v1/projects/{pid}/papers/{p1_id}/restore")
        assert res_resp.status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/papers").json()["total"] == 2

        # Export CSV BOM & formula guard
        csv_resp = client.get(f"/api/v1/projects/{pid}/papers/export.csv")
        assert csv_resp.status_code == 200
        raw_bytes = csv_resp.content
        assert raw_bytes.startswith(b"\xef\xbb\xbf")
        text = raw_bytes.decode("utf-8-sig")
        assert "'+cmd|'/C calc'!A0" in text

        from app.services.export import escape_csv_cell

        assert escape_csv_cell("  +SUM(A1)") == "'  +SUM(A1)"
        assert escape_csv_cell("=1+1") == "'=1+1"
