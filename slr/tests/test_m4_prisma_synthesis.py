from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_db_engine, create_session_factory
from app.main import create_app
from app.models import Paper, SearchRun


def test_prisma_counts_after_rerun_and_screening(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]

        engine = create_db_engine(test_settings.database_url)
        SessionLocal = create_session_factory(engine)
        with SessionLocal() as db:
            r1 = SearchRun(
                project_id=pid,
                status="done",
                keyword="sepsis",
                boolean_query="sepsis",
                run_fingerprint="fp1",
                sources=["openalex", "semantic_scholar"],
                n_identified_total=6,
                n_by_source={"openalex": 4, "semantic_scholar": 2},
                n_duplicates=2,
                n_existing_skipped=0,
                n_new=4,
            )
            r2 = SearchRun(
                project_id=pid,
                status="done",
                keyword="sepsis",
                boolean_query="sepsis",
                run_fingerprint="fp1",
                sources=["openalex"],
                n_identified_total=4,
                n_by_source={"openalex": 4},
                n_duplicates=0,
                n_existing_skipped=4,
                n_new=0,
            )
            db.add_all([r1, r2])
            db.flush()

            db.add_all(
                [
                    Paper(
                        project_id=pid,
                        doi="10.1000/p1",
                        title="Inc Extracted",
                        title_norm="inc extracted",
                        screening_status="include",
                        status="extracted",
                        pdf_path="/data/projects/1/pdfs/1.pdf",
                        extracted_json={"doi": "10.1000/p1"},
                    ),
                    Paper(
                        project_id=pid,
                        doi="10.1000/p2",
                        title="Inc Manual Needed",
                        title_norm="inc manual needed",
                        screening_status="include",
                        status="manual_needed",
                        pdf_path=None,
                    ),
                    Paper(
                        project_id=pid,
                        doi="10.1000/p3",
                        title="Excluded Study",
                        title_norm="excluded study",
                        screening_status="exclude",
                        screening_reason="Animal study",
                    ),
                    Paper(
                        project_id=pid,
                        doi="10.1000/p4",
                        title="Pending Study",
                        title_norm="pending study",
                        screening_status="pending",
                    ),
                ]
            )
            db.commit()
        engine.dispose()

        resp = client.get(f"/api/v1/projects/{pid}/prisma")
        assert resp.status_code == 200
        stats = resp.json()

        ident = stats["identification"]
        scr = stats["screening"]
        ret = stats["retrieval"]
        ext = stats["extraction"]

        assert ident["total_records_identified"] == 10
        assert ident["duplicates_removed"] == 2
        assert ident["existing_skipped"] == 4
        assert ident["unique_records_screened"] == 3
        assert ident["unique_records_screened"] == scr["excluded"] + scr["included"]

        assert scr["included"] == 2
        assert scr["excluded"] == 1
        assert scr["pending"] == 1
        assert scr["excluded_by_reason"] == {"Animal study": 1}

        assert scr["included"] == ret["retrieved"] + ret["not_retrieved"]
        assert ret["retrieved"] == 1
        assert ret["not_retrieved"] == 1
        assert ret["retrieved"] >= ext["extracted"] + ext["ocr_needed"]
        assert ext["extracted"] == 1


def test_synthesis_csv_dynamic_columns_and_formula_injection(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        proj_detail = client.get(f"/api/v1/projects/{pid}").json()
        new_schema = list(proj_detail["extraction_schema"]) + [
            {
                "key": "sample_size",
                "label": "Cỡ mẫu",
                "type": "string",
                "required": True,
                "description": "Sample size",
            }
        ]
        patch_resp = client.patch(
            f"/api/v1/projects/{pid}", json={"extraction_schema": new_schema}
        )
        assert patch_resp.status_code == 200
        schema_hash = patch_resp.json()["extraction_schema_hash"]

        engine = create_db_engine(test_settings.database_url)
        SessionLocal = create_session_factory(engine)
        with SessionLocal() as db:
            db.add(
                Paper(
                    project_id=pid,
                    doi="10.1000/inj",
                    title="Safe Title",
                    title_norm="safe title",
                    year=2025,
                    screening_status="include",
                    status="extracted",
                    pdf_path="/data/p.pdf",
                    extraction_schema_hash=schema_hash,
                    extracted_json={
                        "doi": "=1+1",
                        "research_objective": "  +cmd|'/C calc'!A0",
                        "methodology": "@SUM(A1:A10)",
                        "dataset": "MIMIC-IV",
                        "key_findings": ["=HYPERLINK(\"http://evil\")", "AUROC 0.91"],
                        "limitations": "-10% missing",
                        "future_work": "Prospective study",
                        "sample_size": "68,420 ICU stays",
                    },
                )
            )
            db.commit()
        engine.dispose()

        matrix_resp = client.get(f"/api/v1/projects/{pid}/synthesis")
        assert matrix_resp.status_code == 200
        matrix = matrix_resp.json()
        assert any(col["key"] == "sample_size" for col in matrix["columns"])
        assert len(matrix["rows"]) == 1
        assert matrix["rows"][0]["schema_stale"] is False

        csv_resp = client.get(f"/api/v1/projects/{pid}/synthesis/export.csv")
        assert csv_resp.status_code == 200
        assert csv_resp.content.startswith(b"\xef\xbb\xbf")
        csv_text = csv_resp.content.decode("utf-8-sig")
        assert "Cỡ mẫu (sample_size)" in csv_text
        assert "68,420 ICU stays" in csv_text
        assert "'=1+1" in csv_text
        assert "'  +cmd|'/C calc'!A0" in csv_text
        assert "'@SUM(A1:A10)" in csv_text
        assert "'-10% missing" in csv_text
        assert "'=HYPERLINK" in csv_text
