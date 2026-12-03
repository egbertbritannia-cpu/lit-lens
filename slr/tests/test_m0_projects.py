from __future__ import annotations


from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_db_engine, create_session_factory
from app.models import Paper


def test_delete_last_project_returns_409(client: TestClient) -> None:
    list_resp = client.get("/api/v1/projects")
    assert list_resp.status_code == 200
    projects = list_resp.json()
    assert len(projects) == 1
    proj_id = projects[0]["id"]

    del_resp = client.delete(f"/api/v1/projects/{proj_id}")
    assert del_resp.status_code == 409
    err = del_resp.json()
    assert err["code"] == "LAST_PROJECT_CANNOT_DELETE"


def test_project_schema_validation_rejects_invalid_field_key_or_duplicate_keys(
    client: TestClient,
) -> None:
    bad_key_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Bad Schema",
            "extraction_schema": [
                {"key": "123 bad", "label": "Bad", "type": "string", "required": True}
            ],
        },
    )
    assert bad_key_resp.status_code == 422
    assert bad_key_resp.json()["code"] == "VALIDATION_ERROR"

    dup_key_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Dup Keys",
            "extraction_schema": [
                {"key": "sample_size", "label": "Sample 1", "type": "string", "required": True},
                {"key": "sample_size", "label": "Sample 2", "type": "number", "required": False},
            ],
        },
    )
    assert dup_key_resp.status_code == 422
    assert dup_key_resp.json()["code"] == "INVALID_SCHEMA"


def test_duplicate_and_delete_project_isolates_pdfs(
    client: TestClient, test_settings: Settings
) -> None:
    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Source Project",
            "research_question": "How does ML help ICU?",
            "inclusion_criteria": "English peer-reviewed",
            "exclusion_criteria": "Non-human studies",
        },
    )
    assert create_resp.status_code == 201
    src_id = create_resp.json()["id"]

    # Seed 1 paper with a real PDF file in src project directory
    src_pdf_dir = test_settings.data_dir / "projects" / str(src_id) / "pdfs"
    src_pdf_dir.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(test_settings.database_url)
    SessionLocal = create_session_factory(engine)
    with SessionLocal() as db:
        paper = Paper(
            project_id=src_id,
            doi="10.1000/iso1",
            title="Isolated Paper",
            title_norm="isolated paper",
            screening_status="include",
            status="oa_downloaded",
        )
        db.add(paper)
        db.flush()
        pdf_file = src_pdf_dir / f"{paper.id}.pdf"
        pdf_file.write_bytes(b"%PDF-1.4\n%test\n")
        paper.pdf_path = str(pdf_file)
        db.commit()
    engine.dispose()

    dup_resp = client.post(
        f"/api/v1/projects/{src_id}/duplicate",
        json={"name": "Cloned Project", "include_papers": True},
    )
    assert dup_resp.status_code == 201
    dup_id = dup_resp.json()["id"]
    assert dup_id != src_id
    assert dup_resp.json()["paper_count"] == 1
    assert dup_resp.json()["pdf_count"] == 1

    # Delete source project -> its PDF dir must be gone, clone's PDF must still exist
    del_resp = client.delete(f"/api/v1/projects/{src_id}")
    assert del_resp.status_code == 204
    assert not (test_settings.data_dir / "projects" / str(src_id)).exists()

    dup_pdf_dir = test_settings.data_dir / "projects" / str(dup_id) / "pdfs"
    cloned_pdfs = list(dup_pdf_dir.glob("*.pdf"))
    assert len(cloned_pdfs) == 1
    assert cloned_pdfs[0].read_bytes().startswith(b"%PDF-1.4")


def test_switch_project_isolates_papers_and_counts(
    client: TestClient, test_settings: Settings
) -> None:
    p1 = client.post("/api/v1/projects", json={"name": "Alpha"}).json()
    p2 = client.post("/api/v1/projects", json={"name": "Beta"}).json()

    engine = create_db_engine(test_settings.database_url)
    SessionLocal = create_session_factory(engine)
    with SessionLocal() as db:
        db.add(
            Paper(
                project_id=p1["id"],
                doi="10.1000/shared",
                title="Shared Paper",
                title_norm="shared paper",
                screening_status="include",
            )
        )
        db.commit()
    engine.dispose()

    p1_detail = client.get(f"/api/v1/projects/{p1['id']}").json()
    p2_detail = client.get(f"/api/v1/projects/{p2['id']}").json()
    assert p1_detail["paper_count"] == 1
    assert p1_detail["included_count"] == 1
    assert p2_detail["paper_count"] == 0
    assert p2_detail["included_count"] == 0

    # Patch custom schema field on Beta
    new_schema = list(p2_detail["extraction_schema"]) + [
        {
            "key": "sample_size",
            "label": "Cỡ mẫu",
            "type": "string",
            "required": False,
            "description": "Số lượng mẫu",
        }
    ]
    patch_resp = client.patch(
        f"/api/v1/projects/{p2['id']}",
        json={"extraction_schema": new_schema},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["extraction_schema_hash"] != p2_detail["extraction_schema_hash"]
    assert len(patch_resp.json()["extraction_schema"]) == len(p2_detail["extraction_schema"]) + 1
