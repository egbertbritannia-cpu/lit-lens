"""Real PostgreSQL smoke tests run in CI, or locally with TEST_POSTGRES_URL."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.main import create_app
from app.models import LibraryRecord, Paper, Project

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


def test_sqlite_cloud_migration_preserves_files_links_and_sequences(tmp_path: Path, monkeypatch):
    from scripts import migrate_cloud

    source_url = f"sqlite:///{(tmp_path / 'source.db').as_posix()}"
    source = create_db_engine(source_url)
    target = create_db_engine(URL)
    Base.metadata.drop_all(target)
    Base.metadata.create_all(target)
    Base.metadata.create_all(source)
    pdf = tmp_path / "old.pdf"
    pdf.write_bytes(b"%PDF-1.4 migration fixture")
    uploaded = []

    def fake_upload(settings, content, destination, mime):
        uploaded.append(content)
        return "drive://migrated_pdf"

    monkeypatch.setattr(migrate_cloud, "save_file", fake_upload)
    settings = Settings(database_url=URL, data_dir=tmp_path, storage_backend="google_drive")
    try:
        with create_session_factory(source)() as db:
            db.add(Project(id=7, name="Existing research"))
            db.flush()
            db.add(Paper(id=12, project_id=7, title="Original", title_norm="original", pdf_path=str(pdf)))
            db.flush()
            db.add(Paper(id=3, project_id=7, title="Duplicate", title_norm="duplicate", possible_duplicate_of=12, pdf_path=str(pdf)))
            db.commit()
        assert migrate_cloud.migrate(source_url, settings)["papers"] == 2
        assert uploaded == []
        counts = migrate_cloud.migrate(source_url, settings, apply=True)
        assert counts["projects"] == 1
        assert uploaded == [pdf.read_bytes()]
        with create_session_factory(target)() as db:
            assert db.get(Paper, 3).possible_duplicate_of == 12
            assert db.get(Paper, 12).pdf_path == "drive://migrated_pdf"
            new_project = Project(name="After migration")
            db.add(new_project)
            db.flush()
            assert new_project.id > 7
            db.rollback()
        with pytest.raises(ValueError, match="not empty"):
            migrate_cloud.migrate(source_url, settings, apply=True)
        with create_session_factory(source)() as db:
            assert db.get(Paper, 12).pdf_path == str(pdf)
        assert pdf.is_file()
    finally:
        Base.metadata.drop_all(target)
        source.dispose()
        target.dispose()
