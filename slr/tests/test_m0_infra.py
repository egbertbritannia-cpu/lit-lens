from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.main import create_app
from app.models import ModuleJob, Paper, Project, SearchRun


def test_health_returns_200_and_bootstraps_single_empty_project(
    client: TestClient, test_settings: Settings
) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db_ok"] is True
    assert "services" in body
    assert body["services"]["gemini_configured"] is True
    assert body["services"]["unpaywall_configured"] is True

    engine = create_db_engine(test_settings.database_url)
    SessionLocal = create_session_factory(engine)
    with SessionLocal() as db:
        assert db.query(Project).count() == 1
        assert db.query(Paper).count() == 0
        pragma_fk = db.execute(text("PRAGMA foreign_keys")).scalar()
        assert pragma_fk == 1
    engine.dispose()


def test_unique_doi_scoped_per_project(db_session: Session) -> None:
    p1 = Project(name="P1")
    p2 = Project(name="P2")
    db_session.add_all([p1, p2])
    db_session.flush()

    db_session.add(Paper(project_id=p1.id, doi="10.1000/xyz", title="A", title_norm="a"))
    db_session.add(Paper(project_id=p2.id, doi="10.1000/xyz", title="A", title_norm="a"))
    db_session.commit()

    db_session.add(Paper(project_id=p1.id, doi="10.1000/xyz", title="Dup", title_norm="dup"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Multiple NULL DOIs within the same project are allowed in SQLite
    db_session.add(Paper(project_id=p1.id, doi=None, title="No DOI 1", title_norm="no doi 1"))
    db_session.add(Paper(project_id=p1.id, doi=None, title="No DOI 2", title_norm="no doi 2"))
    db_session.commit()
    assert db_session.query(Paper).filter(Paper.project_id == p1.id).count() == 3


def test_startup_resets_orphaned_jobs_and_runs(tmp_path: Path) -> None:
    data_dir = tmp_path / "orphan_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "orphan.db"
    settings = Settings(database_url=f"sqlite:///{db_path.as_posix()}", data_dir=data_dir)

    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)
    SessionLocal = create_session_factory(engine)
    with SessionLocal() as db:
        proj = Project(name="Orphan Test")
        db.add(proj)
        db.flush()
        run = SearchRun(
            project_id=proj.id,
            status="running",
            keyword="ml",
            boolean_query="ml",
            run_fingerprint="fp1",
            sources=["openalex"],
        )
        job = ModuleJob(
            project_id=proj.id,
            job_type="pdf_download",
            status="queued",
        )
        db.add_all([run, job])
        db.commit()
        run_id = run.id
        job_id = job.id
    engine.dispose()

    app = create_app(settings)
    with TestClient(app) as c:
        resp = c.get("/health")
        assert resp.status_code == 200

    engine2 = create_db_engine(settings.database_url)
    SessionLocal2 = create_session_factory(engine2)
    with SessionLocal2() as db:
        refreshed_run = db.get(SearchRun, run_id)
        refreshed_job = db.get(ModuleJob, job_id)
        assert refreshed_run is not None
        assert refreshed_run.status == "failed"
        assert refreshed_run.error is not None
        assert refreshed_job is not None
        assert refreshed_job.status == "failed"
        assert refreshed_job.error is not None
    engine2.dispose()


def test_error_response_contract_on_404(client: TestClient) -> None:
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert set(body.keys()) >= {"code", "message", "details"}
