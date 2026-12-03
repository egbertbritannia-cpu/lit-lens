"""Tests for library migration script."""
from pathlib import Path
import pytest
from sqlalchemy import inspect

from app.models import LibraryRecord, ProjectPaperLink, LibraryPdfVersion, Project, Paper


def test_migration_keeps_same_title_papers_without_doi_separate(db_session, tmp_path):
    from app.services.migration_script import migrate_to_library

    project = Project(name="Titles")
    db_session.add(project)
    db_session.flush()
    db_session.add_all([
        Paper(project_id=project.id, title="Same title", title_norm="same title", authors=["A"]),
        Paper(project_id=project.id, title="Same title", title_norm="same title", authors=["B"]),
    ])
    db_session.commit()
    first = migrate_to_library(db_session, data_dir=tmp_path)
    second = migrate_to_library(db_session, data_dir=tmp_path)
    assert first.n_library_records_created == 2
    assert first.n_links_created == 2
    assert second.n_library_records_created == 0
    assert second.n_links_created == 0


def test_migration_resumes_after_interruption_without_duplicate_no_doi_records(db_session, tmp_path, monkeypatch):
    from app.services.migration_script import migrate_to_library

    project = Project(name="Interrupted migration")
    db_session.add(project)
    db_session.flush()
    pdf = tmp_path / "legacy.pdf"
    pdf.write_bytes(b"%PDF-1.4\nold document")
    papers = [Paper(project_id=project.id, doi=None if i % 2 == 0 else f"10.1234/paper-{i}",
                    title=f"Distinct record {i}", title_norm=f"distinct record {i}",
                    pdf_path=str(pdf) if i == 3 else None, screening_status="include" if i == 3 else "pending",
                    extracted_json={"old": "manual"} if i == 3 else None,
                    extraction_schema_hash="old-schema" if i == 3 else None) for i in range(10)]
    db_session.add_all(papers)
    db_session.commit()
    paper_id = papers[3].id
    original_commit = db_session.commit
    commits = 0

    def interrupt_after_three_links():
        nonlocal commits
        commits += 1
        if commits == 5:
            raise RuntimeError("simulated interruption")
        original_commit()

    monkeypatch.setattr(db_session, "commit", interrupt_after_three_links)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        migrate_to_library(db_session, data_dir=tmp_path)
    db_session.rollback()
    assert db_session.query(LibraryRecord).count() == 10
    assert db_session.query(ProjectPaperLink).count() == 3
    monkeypatch.setattr(db_session, "commit", original_commit)
    result = migrate_to_library(db_session, data_dir=tmp_path)
    assert result.n_library_records_created == 0
    assert result.n_links_created == 7
    assert db_session.query(LibraryRecord).count() == 10
    assert db_session.query(ProjectPaperLink).count() == 10
    paper = db_session.get(Paper, paper_id)
    assert paper is not None and paper.extracted_json == {"old": "manual"}
    assert paper.extraction_schema_hash == "old-schema"
    assert Path(paper.pdf_path).read_bytes() == pdf.read_bytes()
    assert migrate_to_library(db_session, data_dir=tmp_path).n_links_created == 0


def test_migration_resumes_3000_papers_across_six_projects(db_session, tmp_path, monkeypatch):
    from app.services.migration_script import migrate_to_library

    projects = [Project(name=f"Review {i}") for i in range(6)]
    db_session.add_all(projects)
    db_session.flush()
    papers = [Paper(project_id=project.id, doi=f"10.1234/study-{project_index}-{i}" if i % 2 else None,
                    title=f"Record {project_index}-{i}", title_norm=f"record {project_index} {i}",
                    pdf_path=str(tmp_path / "missing.pdf") if project_index == 2 and i == 499 else None)
              for project_index, project in enumerate(projects) for i in range(500)]
    db_session.add_all(papers)
    db_session.commit()
    original_commit = db_session.commit
    commits = 0

    def interrupt_after_1500():
        nonlocal commits
        commits += 1
        if commits == 1502:
            raise RuntimeError("simulated process stop")
        original_commit()

    monkeypatch.setattr(db_session, "commit", interrupt_after_1500)
    with pytest.raises(RuntimeError, match="simulated process stop"):
        migrate_to_library(db_session, data_dir=tmp_path)
    db_session.rollback()
    assert db_session.query(LibraryRecord).count() == 3000
    assert db_session.query(ProjectPaperLink).count() == 1500
    monkeypatch.setattr(db_session, "commit", original_commit)
    resumed = migrate_to_library(db_session, data_dir=tmp_path)
    assert resumed.n_library_records_created == 0
    assert resumed.n_links_created == 1500
    assert len(resumed.missing_pdfs) == 1
    assert db_session.query(ProjectPaperLink).count() == 3000
    assert db_session.query(LibraryRecord).count() == 3000


def test_migration_recovers_pdf_missing_on_first_run(db_session, tmp_path):
    from app.services.migration_script import migrate_to_library

    project = Project(name="Recover PDF")
    db_session.add(project)
    db_session.flush()
    pdf_path = tmp_path / "recovered.pdf"
    paper = Paper(project_id=project.id, title="Missing PDF", title_norm="missing pdf",
                  pdf_path=str(pdf_path), screening_status="include")
    db_session.add(paper)
    db_session.commit()
    first = migrate_to_library(db_session, data_dir=tmp_path)
    assert len(first.missing_pdfs) == 1
    link = db_session.query(ProjectPaperLink).one()
    assert link.pdf_version_id is None
    pdf_path.write_bytes(b"%PDF-1.4\nrecovered")
    second = migrate_to_library(db_session, data_dir=tmp_path)
    assert second.n_links_created == 0
    assert second.n_pdfs_moved == 1
    db_session.refresh(link)
    assert link.pdf_version_id is not None
    assert Path(db_session.get(LibraryPdfVersion, link.pdf_version_id).file_path).read_bytes() == pdf_path.read_bytes()
    assert migrate_to_library(db_session, data_dir=tmp_path).n_pdfs_moved == 0


def test_migration_restores_missing_library_version_from_another_project(db_session, tmp_path):
    from app.services.migration_script import migrate_to_library

    first, second = Project(name="A"), Project(name="B")
    db_session.add_all([first, second])
    db_session.flush()
    source_a, source_b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    source_a.write_bytes(b"%PDF-1.4\nsame content")
    source_b.write_bytes(source_a.read_bytes())
    db_session.add(Paper(project_id=first.id, doi="10.1234/shared", title="A", title_norm="a", pdf_path=str(source_a)))
    db_session.commit()
    assert migrate_to_library(db_session, data_dir=tmp_path).n_pdfs_moved == 1
    version = db_session.query(LibraryPdfVersion).one()
    library_path = Path(version.file_path)
    library_path.unlink()
    db_session.add(Paper(project_id=second.id, doi="10.1234/shared", title="B", title_norm="b", pdf_path=str(source_b)))
    db_session.commit()
    resumed = migrate_to_library(db_session, data_dir=tmp_path)
    assert resumed.errors == []
    assert library_path.read_bytes() == source_b.read_bytes()
    assert db_session.query(LibraryPdfVersion).count() == 1
    assert {link.pdf_version_id for link in db_session.query(ProjectPaperLink).all()} == {version.id}


@pytest.mark.parametrize("corrupt", [False, True])
def test_migration_recovers_missing_or_corrupt_library_copy_from_original(db_session, tmp_path, corrupt):
    from app.services.migration_script import migrate_to_library

    project = Project(name="Recover original")
    db_session.add(project)
    db_session.flush()
    source = tmp_path / "source.pdf"
    original = b"%PDF-1.4\nverified original"
    source.write_bytes(original)
    paper = Paper(project_id=project.id, doi="10.1234/recover", title="Recovery", title_norm="recovery", pdf_path=str(source))
    db_session.add(paper)
    db_session.commit()
    assert migrate_to_library(db_session, data_dir=tmp_path).n_pdfs_moved == 1
    destination = Path(db_session.query(LibraryPdfVersion).one().file_path)
    if corrupt:
        destination.write_bytes(b"%PDF-1.4\ncorrupt content")
    else:
        destination.unlink()
    resumed = migrate_to_library(db_session, data_dir=tmp_path)
    assert resumed.errors == []
    assert destination.read_bytes() == original
    assert db_session.query(LibraryPdfVersion).count() == 1


def test_migration_creates_library_tables_with_indexes(db_session):
    """Verify Alembic migration creates 4 tables with correct indexes."""
    # Verify 4 tables exist
    inspector = inspect(db_session.bind)
    tables = inspector.get_table_names()
    assert "library_records" in tables
    assert "project_paper_links" in tables
    assert "library_pdf_versions" in tables
    assert "import_batches" in tables
    
    # Verify indexes on library_records
    indexes = inspector.get_indexes("library_records")
    index_cols = [tuple(idx["column_names"]) for idx in indexes]
    assert ("doi",) in index_cols
    assert ("title_norm",) in index_cols
    assert ("year",) in index_cols


def test_migration_script_idempotent_and_resumable(db_session, tmp_path):
    """Verify migration can run multiple times without duplicating data."""
    # Setup: 2 projects, 3 papers (2 with same DOI), 1 PDF
    proj_a = Project(name="Project A")
    proj_b = Project(name="Project B")
    db_session.add_all([proj_a, proj_b])
    db_session.flush()
    
    paper_a1 = Paper(
        project_id=proj_a.id,
        doi="10.1000/1",
        title="Paper 1",
        title_norm="paper 1",
        year=2023,
        authors=["Smith J"],
        citations=50,
    )
    paper_a2 = Paper(
        project_id=proj_a.id,
        doi="10.1000/2",
        title="Paper 2",
        title_norm="paper 2",
        year=2024,
    )
    paper_b1 = Paper(
        project_id=proj_b.id,
        doi="10.1000/1",
        title="Paper 1",
        title_norm="paper 1",
        year=2023,
        screening_status="included",
    )
    
    # Create PDF file for paper_a2
    pdf_dir = tmp_path / "projects" / str(proj_a.id) / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = pdf_dir / f"{paper_a2.id}.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\nFake PDF content")
    paper_a2.pdf_path = str(pdf_path)
    
    db_session.add_all([paper_a1, paper_a2, paper_b1])
    db_session.commit()
    
    # Import migration script (will be created)
    from app.services.migration_script import migrate_to_library
    
    # Run migration first time
    result = migrate_to_library(db_session, dry_run=False, data_dir=tmp_path)
    assert result.n_library_records_created == 2  # DOI 10.1000/1 and 10.1000/2
    assert result.n_links_created == 3  # 2 from A, 1 from B
    assert result.n_pdfs_moved == 1  # Only paper_a2 has PDF
    
    # Run migration second time (idempotent)
    result2 = migrate_to_library(db_session, dry_run=False, data_dir=tmp_path)
    assert result2.n_library_records_created == 0  # Already exist
    assert result2.n_links_created == 0
    assert result2.n_pdfs_moved == 0
    
    # Verify library_records
    records = db_session.query(LibraryRecord).all()
    assert len(records) == 2
    
    record_1 = db_session.query(LibraryRecord).filter_by(doi="10.1000/1").one()
    assert record_1.title == "Paper 1"
    assert record_1.year == 2023
    assert record_1.citations == 50  # Max from both papers
    
    # Verify project_paper_links
    links = db_session.query(ProjectPaperLink).all()
    assert len(links) == 3
    
    link_a1 = db_session.query(ProjectPaperLink).filter_by(
        project_id=proj_a.id, library_record_id=record_1.id
    ).one()
    assert link_a1.screening_status == "pending"
    
    link_b1 = db_session.query(ProjectPaperLink).filter_by(
        project_id=proj_b.id, library_record_id=record_1.id
    ).one()
    assert link_b1.screening_status == "included"
    
    # Verify PDF moved to library
    record_2 = db_session.query(LibraryRecord).filter_by(doi="10.1000/2").one()
    pdf_versions = db_session.query(LibraryPdfVersion).filter_by(
        library_record_id=record_2.id
    ).all()
    assert len(pdf_versions) == 1
    assert pdf_versions[0].version == 1
    assert Path(pdf_versions[0].file_path).exists()
    assert paper_a2.pdf_path == pdf_versions[0].file_path
    pdf_path.unlink()
    assert Path(paper_a2.pdf_path).read_bytes() == b"%PDF-1.4\nFake PDF content"


def test_pdf_versioning_isolates_different_files_same_doi(db_session, tmp_path):
    """Verify different PDF files for same DOI create separate versions."""
    # Project A tải PDF từ arXiv, Project B tải PDF từ publisher
    proj_a = Project(name="A")
    proj_b = Project(name="B")
    db_session.add_all([proj_a, proj_b])
    db_session.flush()
    
    doi = "10.1000/test"
    
    # Create PDFs with different content
    pdf_dir_a = tmp_path / "projects" / str(proj_a.id) / "pdfs"
    pdf_dir_b = tmp_path / "projects" / str(proj_b.id) / "pdfs"
    pdf_dir_a.mkdir(parents=True, exist_ok=True)
    pdf_dir_b.mkdir(parents=True, exist_ok=True)
    
    paper_a = Paper(
        project_id=proj_a.id,
        doi=doi,
        title="Test Paper",
        title_norm="test paper",
    )
    paper_b = Paper(
        project_id=proj_b.id,
        doi=doi,
        title="Test Paper",
        title_norm="test paper",
    )
    db_session.add_all([paper_a, paper_b])
    db_session.flush()
    
    pdf_path_a = pdf_dir_a / f"{paper_a.id}.pdf"
    pdf_path_b = pdf_dir_b / f"{paper_b.id}.pdf"
    pdf_path_a.write_bytes(b"%PDF-1.4\narXiv version content")
    pdf_path_b.write_bytes(b"%PDF-1.4\nPublisher version content")
    
    paper_a.pdf_path = str(pdf_path_a)
    paper_b.pdf_path = str(pdf_path_b)
    db_session.commit()
    
    # Migrate
    from app.services.migration_script import migrate_to_library
    result = migrate_to_library(db_session, dry_run=False, data_dir=tmp_path)
    
    assert result.n_library_records_created == 1  # Same DOI
    assert result.n_pdfs_moved == 2  # 2 different files
    
    # Verify 2 versions exist
    record = db_session.query(LibraryRecord).filter_by(doi=doi).one()
    versions = db_session.query(LibraryPdfVersion).filter_by(
        library_record_id=record.id
    ).order_by(LibraryPdfVersion.version).all()
    
    assert len(versions) == 2
    assert versions[0].file_hash != versions[1].file_hash
    
    # Verify each project link points to correct version
    link_a = db_session.query(ProjectPaperLink).filter_by(
        project_id=proj_a.id, library_record_id=record.id
    ).one()
    link_b = db_session.query(ProjectPaperLink).filter_by(
        project_id=proj_b.id, library_record_id=record.id
    ).one()
    
    assert link_a.pdf_version_id != link_b.pdf_version_id
    
    # Verify files content matches
    pdf_v1 = db_session.query(LibraryPdfVersion).get(link_a.pdf_version_id)
    pdf_v2 = db_session.query(LibraryPdfVersion).get(link_b.pdf_version_id)
    
    content_a = Path(pdf_v1.file_path).read_bytes()
    content_b = Path(pdf_v2.file_path).read_bytes()
    
    assert b"arXiv version" in content_a or b"Publisher version" in content_a
    assert b"arXiv version" in content_b or b"Publisher version" in content_b
    assert content_a != content_b


@pytest.mark.parametrize("bootstrapped", [False, True])
def test_correction_table_upgrade_after_existing_database_bootstrap(tmp_path, monkeypatch, bootstrapped):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text
    from app.db import Base, create_db_engine

    database_url = f"sqlite:///{(tmp_path / 'upgrade.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    config = Config("alembic.ini")
    command.upgrade(config, "0002_add_library_tables")
    engine = create_db_engine(database_url)
    try:
        assert "import_row_corrections" not in inspect(engine).get_table_names()
        # Application startup creates missing tables before the optional Alembic upgrade.
        if bootstrapped:
            Base.metadata.create_all(bind=engine)
        command.upgrade(config, "head")
        assert "import_row_corrections" in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0005_workspace_state"
    finally:
        engine.dispose()


@pytest.mark.parametrize("via_startup", [False, True])
def test_unique_doi_upgrade_preserves_legacy_links_and_metadata(tmp_path, monkeypatch, via_startup):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect
    from sqlalchemy.orm import Session
    from app.config import Settings
    from app.db import create_db_engine
    from app.main import create_app
    from fastapi.testclient import TestClient

    database_url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    config = Config("alembic.ini")
    command.upgrade(config, "0003_import_row_corrections")
    engine = create_db_engine(database_url)
    try:
        with Session(engine) as db:
            projects = [Project(name="A"), Project(name="B")]
            records = [
                LibraryRecord(doi="10.1000/dup", title="First", title_norm="first", year=2020,
                              metadata_sources={"import_rows": [{"batch_id": 1, "row": 1}]}),
                LibraryRecord(doi="https://doi.org/10.1000/DUP", title="Second", title_norm="second", year=2021,
                              metadata_sources={"import_rows": [{"batch_id": 2, "row": 1}]}),
            ]
            db.add_all([*projects, *records])
            db.flush()
            db.add_all([ProjectPaperLink(project_id=projects[0].id, library_record_id=records[0].id,
                                        screening_status="include", screening_reason="A"),
                        ProjectPaperLink(project_id=projects[1].id, library_record_id=records[1].id,
                                        screening_status="exclude", screening_reason="B", extracted_json={"old": "data"})])
            db.commit()
        if via_startup:
            with TestClient(create_app(Settings(database_url=database_url, data_dir=tmp_path))):
                pass
        else:
            command.upgrade(config, "head")
        with Session(engine) as db:
            records = db.query(LibraryRecord).all()
            assert len(records) == 1 and records[0].doi == "10.1000/dup"
            assert len(records[0].metadata_sources["import_rows"]) == 2
            assert records[0].metadata_sources["merged_metadata"][0]["year"] == 2021
            links = db.query(ProjectPaperLink).order_by(ProjectPaperLink.project_id).all()
            assert [link.screening_status for link in links] == ["include", "exclude"]
            assert links[1].extracted_json == {"old": "data"}
            assert links[0].library_record_id == links[1].library_record_id == records[0].id
        assert next(index for index in inspect(engine).get_indexes("library_records") if index["name"] == "uq_library_records_doi")["unique"]
    finally:
        engine.dispose()


def test_unique_doi_upgrade_retains_conflicting_review_history(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.orm import Session
    from app.db import create_db_engine
    from app.config import Settings
    from app.main import create_app
    from fastapi.testclient import TestClient

    database_url = f"sqlite:///{(tmp_path / 'colliding-review.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    config = Config("alembic.ini")
    command.upgrade(config, "0003_import_row_corrections")
    engine = create_db_engine(database_url)
    try:
        with Session(engine) as db:
            project = Project(name="Review history")
            db.add(project)
            db.flush()
            papers = [Paper(project_id=project.id, doi="10.1000/same", title="First", title_norm="first"),
                      Paper(project_id=project.id, doi="https://doi.org/10.1000/SAME", title="Second", title_norm="second",
                            screening_status="exclude", screening_reason="old decision", status="extracted",
                            extracted_json={"review": 1}, extraction_schema_hash="schema-1")]
            records = [LibraryRecord(doi=paper.doi, title=paper.title, title_norm=paper.title_norm) for paper in papers]
            db.add_all([*papers, *records])
            db.flush()
            pdf = tmp_path / "second.pdf"
            pdf.write_bytes(b"%PDF-1.4\nold version")
            version = LibraryPdfVersion(library_record_id=records[1].id, version=1, file_path=str(pdf),
                                        file_hash="old-version", file_size_bytes=pdf.stat().st_size)
            db.add(version)
            db.flush()
            db.add_all([ProjectPaperLink(project_id=project.id, library_record_id=record.id,
                                        screening_status="include" if i == 0 else "exclude",
                                        screening_reason=None if i == 0 else "old decision",
                                        extracted_json={"review": i}, extraction_schema_hash=f"schema-{i}",
                                        pdf_version_id=version.id if i == 1 else None,
                                        provenance_json=[{"review_paper_id": papers[i].id}])
                        for i, record in enumerate(records)])
            db.commit()
            second_paper_id = papers[1].id
            first_paper_id = papers[0].id
            project_id = project.id
        command.upgrade(config, "head")
        with Session(engine) as db:
            link = db.query(ProjectPaperLink).one()
            history = next(item for item in link.provenance_json if item.get("merged_paper_id") == second_paper_id)
            assert history["screening_status"] == "exclude"
            assert history["screening_reason"] == "old decision"
            assert history["extracted_json"] == {"review": 1}
            assert history["extraction_schema_hash"] == "schema-1"
            assert link.extracted_json == {"review": 0}
        with TestClient(create_app(Settings(database_url=database_url, data_dir=tmp_path))) as client:
            old = client.get(f"/api/v1/projects/{project_id}/papers/{second_paper_id}")
            assert old.status_code == 200
            assert old.json()["extracted_json"] == {"review": 1}
            assert client.get(f"/api/v1/projects/{project_id}/papers/{second_paper_id}/pdf").content == b"%PDF-1.4\nold version"
            assert client.post(f"/api/v1/projects/{project_id}/papers/{second_paper_id}/restore").status_code == 409
            assert client.get(f"/api/v1/projects/{project_id}/papers").json()["total"] == 1
            assert client.delete(f"/api/v1/projects/{project_id}/papers/{first_paper_id}").status_code == 200
            assert client.get(f"/api/v1/projects/{project_id}/papers/{second_paper_id}").status_code == 404
    finally:
        engine.dispose()


def test_migration_preserves_soft_delete_missing_pdfs_and_collisions(db_session, tmp_path):
    """Verify soft-delete preservation, missing PDF warnings, and same-project collisions."""
    from datetime import UTC, datetime

    from app.services.migration_script import migrate_to_library

    proj = Project(name="Collision & Soft Delete Project")
    db_session.add(proj)
    db_session.flush()

    deleted_time = datetime(2026, 1, 15, tzinfo=UTC)
    p1 = Paper(
        project_id=proj.id,
        doi="10.1000/collide",
        title="Original Paper",
        title_norm="original paper",
        deleted_at=deleted_time,
        pdf_path=str(tmp_path / "does_not_exist.pdf"),
    )
    p2 = Paper(
        project_id=proj.id,
        doi="https://doi.org/10.1000/collide",
        title="Colliding Paper",
        title_norm="colliding paper",
    )
    db_session.add_all([p1, p2])
    db_session.commit()

    result = migrate_to_library(db_session, dry_run=False, data_dir=tmp_path)
    assert result.n_library_records_created == 1
    assert result.n_links_created == 1
    assert len(result.missing_pdfs) == 1
    assert len(result.same_project_doi_collisions) == 1
    assert result.errors == []

    link = db_session.query(ProjectPaperLink).one()
    assert link.deleted_at is None
    assert link.source_origin == "search"
    assert any(item.get("merged_paper_id") == p1.id for item in link.provenance_json)


def test_migration_preserves_colliding_review_and_pdf_versions(db_session, client, test_settings):
    from app.services.migration_script import migrate_to_library

    project_id = client.post("/api/v1/projects", json={"name": "Same DOI versions"}).json()["id"]
    files = [test_settings.data_dir / "version-a.pdf", test_settings.data_dir / "version-b.pdf"]
    for file, contents in zip(files, [b"%PDF-1.4\nversion a", b"%PDF-1.4\nversion b"]):
        file.write_bytes(contents)
    papers = [Paper(project_id=project_id, doi="10.1000/same", title="First", title_norm="first",
                    screening_status="include", pdf_path=str(files[0]), year=2020),
              Paper(project_id=project_id, doi="https://doi.org/10.1000/SAME", title="Second", title_norm="second",
                    screening_status="exclude", screening_reason="old reason", pdf_path=str(files[1]),
                    year=2021, extracted_json={"saved": "old"}, extraction_schema_hash="schema-old")]
    db_session.add_all(papers)
    db_session.commit()
    first_id, second_id = [paper.id for paper in papers]
    result = migrate_to_library(db_session, data_dir=test_settings.data_dir)
    assert len(result.same_project_doi_collisions) == 1
    assert result.n_pdfs_moved == 2
    assert client.get(f"/api/v1/projects/{project_id}/papers").json()["total"] == 1
    assert client.get(f"/api/v1/projects/{project_id}/papers/{first_id}/pdf").content == b"%PDF-1.4\nversion a"
    assert client.get(f"/api/v1/projects/{project_id}/papers/{second_id}/pdf").content == b"%PDF-1.4\nversion b"
    old = client.get(f"/api/v1/projects/{project_id}/papers/{second_id}").json()
    assert old["screening_reason"] == "old reason" and old["extracted_json"] == {"saved": "old"}
    record = db_session.query(LibraryRecord).filter_by(doi="10.1000/same").one()
    assert [item["year"] for item in record.metadata_sources["legacy_metadata"]] == [2020, 2021]
    again = migrate_to_library(db_session, data_dir=test_settings.data_dir)
    assert again.n_pdfs_moved == 0 and again.n_links_created == 0
    assert db_session.query(LibraryPdfVersion).filter_by(library_record_id=record.id).count() == 2


def test_migration_cli_entrypoint(db_session, test_settings):
    """Verify slr/scripts/migrate_to_library.py CLI runs cleanly with create_db_engine."""
    from scripts.migrate_to_library import main

    exit_code = main(
        [
            "--dry-run",
            "--data-dir",
            str(test_settings.data_dir),
            "--database-url",
            test_settings.database_url,
        ]
    )
    assert exit_code == 0

