"""Real PostgreSQL smoke tests run in CI, or locally with TEST_POSTGRES_URL."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.main import create_app
from app.models import LibraryRecord, Paper

URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is only set for an isolated test database")


def test_postgres_bootstrap_workspace_dashboard_and_import(tmp_path: Path):
    engine = create_db_engine(URL)
    # CI creates an isolated disposable database. Never point this at a production URL.
    Base.metadata.drop_all(engine)
    settings = Settings(database_url=URL, data_dir=tmp_path)
    try:
        with TestClient(create_app(settings)) as client:
            projects = client.get("/api/v1/projects")
            assert projects.status_code == 200, projects.text
            project_id = projects.json()[0]["id"]
            assert client.put("/api/v1/workspace/active-project", json={"project_id": project_id}).status_code == 200
            assert client.get("/api/v1/workspace/active-project").json()["project_id"] == project_id
            response = client.post(f"/api/v1/projects/{project_id}/imports/upload",
                files={"file": ("cloud.csv", b"Title,DOI\nPostgres paper,10.1000/pg\n", "text/csv")},
                data={"enrich": "false", "add_to_project": "true"})
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "done", response.text
            with create_session_factory(engine)() as db:
                record = db.scalar(select(LibraryRecord))
                assert record is not None
                record.authors = ["Cloud Researcher"]
                record.alternate_dois = ["10.1000/alias"]
                # Exercise JSON provenance and unlinked legacy-paper aggregation together.
                db.add(Paper(project_id=project_id, title="Legacy", title_norm="legacy"))
                db.commit()
            for params in ({"q": "Cloud Researcher"}, {"q": "10.1000/alias"}, {"doi": "10.1000/alias"}):
                result = client.get("/api/v1/library/search", params=params)
                assert result.status_code == 200, result.text
                assert result.json()["total"] == 1, result.text
            dashboard = client.get(f"/api/v1/projects/{project_id}/dashboard")
            assert dashboard.status_code == 200, dashboard.text
            assert dashboard.json()["total_papers"] == 2
            assert client.get("/api/v1/projects").json()[0]["paper_count"] == 2
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
