from app.models import LibraryRecord, Project, ProjectPaperLink
from app.services.papers_compat import restore_review_papers


def test_missing_pdf_matches_dashboard_after_file_disappears(db_session, client):
    from pathlib import Path

    record = LibraryRecord(title="Vanishing PDF", title_norm="vanishing pdf")
    db_session.add(record)
    db_session.commit()
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    paper = client.get("/api/v1/projects/1/papers").json()["items"][0]
    client.patch(f"/api/v1/projects/1/papers/{paper['id']}/screening", json={"screening_status": "include"})
    uploaded = client.post(f"/api/v1/projects/1/papers/{paper['id']}/pdf",
                           files={"file": ("paper.pdf", b"%PDF-1.4\ntest", "application/pdf")})
    assert uploaded.status_code == 200
    assert client.get("/api/v1/projects/1/dashboard").json()["missing_pdf_count"] == 0
    version_path = Path(client.get(f"/api/v1/library/{record.id}").json()["pdf_versions"][0]["file_path"])
    version_path.unlink()
    dashboard = client.get("/api/v1/projects/1/dashboard").json()
    filtered = client.get("/api/v1/projects/1/papers", params={"work_filter": "missing_pdf"}).json()
    assert dashboard["pdf_count"] == 0
    assert dashboard["missing_pdf_count"] == filtered["total"] == 1
    assert filtered["items"][0]["id"] == paper["id"]
    assert client.get(f"/api/v1/projects/1/papers/{paper['id']}/pdf").status_code == 404
    recovered = client.post(f"/api/v1/projects/1/papers/{paper['id']}/pdf",
                            files={"file": ("paper.pdf", b"%PDF-1.4\ntest", "application/pdf")})
    assert recovered.status_code == 200
    assert client.get(f"/api/v1/projects/1/papers/{paper['id']}/pdf").content == b"%PDF-1.4\ntest"
    assert client.get("/api/v1/projects/1/dashboard").json()["missing_pdf_count"] == 0


def test_add_from_library_uses_latest_available_pdf(db_session, client):
    from pathlib import Path

    record = LibraryRecord(title="Version recovery", title_norm="version recovery")
    db_session.add(record)
    db_session.commit()
    for content in (b"%PDF-1.4\nfirst", b"%PDF-1.4\nsecond"):
        response = client.post(
            f"/api/v1/projects/1/imports/pdf?target_record_id={record.id}&add_to_project=false",
            files={"file": ("paper.pdf", content, "application/pdf")},
        )
        assert response.status_code == 200
    versions = client.get(f"/api/v1/library/{record.id}").json()["pdf_versions"]
    Path(versions[0]["file_path"]).unlink()
    assert client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]}).status_code == 200
    paper_id = client.get("/api/v1/projects/1/papers").json()["items"][0]["id"]
    assert client.get(f"/api/v1/projects/1/papers/{paper_id}/pdf").content == b"%PDF-1.4\nfirst"


def test_loose_pdf_can_be_stored_without_adding_to_project(client):
    response = client.post(
        "/api/v1/projects/1/imports/pdf?add_to_project=false",
        files={"file": ("old.pdf", b"%PDF-1.4\nold paper", "application/pdf")},
    )
    assert response.status_code == 200
    assert response.json()["project_links"] == []
    assert client.get("/api/v1/projects/1/papers").json()["total"] == 0
    assert client.get("/api/v1/library/search").json()["total"] == 1


def test_pdf_attach_does_not_implicitly_restore_removed_paper(db_session, client):
    record = LibraryRecord(title="Removed", title_norm="removed")
    db_session.add(record)
    db_session.commit()
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    paper = client.get("/api/v1/projects/1/papers").json()["items"][0]
    client.delete(f"/api/v1/projects/1/papers/{paper['id']}")
    response = client.post(
        f"/api/v1/projects/1/imports/pdf?target_record_id={record.id}",
        files={"file": ("old.pdf", b"%PDF-1.4\nold paper", "application/pdf")},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "RESTORE_REQUIRED"
    assert client.get("/api/v1/projects/1/papers").json()["total"] == 0


def test_added_library_paper_can_be_screened_and_updates_dashboard(db_session, client):
    record = LibraryRecord(title="Review paper", title_norm="review paper", doi="10.1234/example")
    db_session.add(record)
    db_session.commit()

    result = client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    assert result.status_code == 200
    prisma = client.get("/api/v1/projects/1/prisma").json()["identification"]
    assert prisma["records_by_source"]["library"] == 1
    assert prisma["unique_records_screened"] == 0
    filtered = client.get("/api/v1/library/search", params={"project_id": 1, "source_origin": "library"}).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == record.id
    papers = client.get("/api/v1/projects/1/papers").json()["items"]
    paper = next(item for item in papers if item["doi"] == "10.1234/example")
    screened = client.patch(
        f"/api/v1/projects/1/papers/{paper['id']}/screening",
        json={"screening_status": "include", "screening_reason": "Relevant"},
    )
    assert screened.status_code == 200
    detail = client.get(f"/api/v1/library/{record.id}").json()
    assert detail["project_links"][0]["screening_status"] == "include"
    assert client.get("/api/v1/projects/1/dashboard").json()["included_count"] == 1
    assert client.get("/api/v1/projects/1/prisma").json()["identification"]["unique_records_screened"] == 1
    missing = client.get("/api/v1/projects/1/papers", params={"work_filter": "missing_pdf"}).json()
    assert missing["total"] == 1
    assert missing["items"][0]["id"] == paper["id"]


def test_uploaded_pdf_is_available_to_another_project_after_source_deleted(db_session, client):
    record = LibraryRecord(title="Shared PDF", title_norm="shared pdf", doi="10.1234/shared")
    db_session.add(record)
    db_session.commit()
    record_id = record.id
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record_id]})
    paper = next(item for item in client.get("/api/v1/projects/1/papers").json()["items"]
                 if item["doi"] == "10.1234/shared")
    client.patch(f"/api/v1/projects/1/papers/{paper['id']}/screening",
                 json={"screening_status": "include"})
    content = b"%PDF-1.4\nshared content"
    response = client.post(f"/api/v1/projects/1/papers/{paper['id']}/pdf",
                           files={"file": ("paper.pdf", content, "application/pdf")})
    assert response.status_code == 200
    assert client.get("/api/v1/projects/1/papers", params={"work_filter": "missing_pdf"}).json()["total"] == 0
    versions = client.get(f"/api/v1/library/{record_id}").json()["pdf_versions"]
    assert len(versions) == 1
    project = client.post("/api/v1/projects", json={"name": "Second"}).json()
    second_id = project["id"]
    client.post(f"/api/v1/projects/{second_id}/library/add",
                json={"library_record_ids": [record_id]})
    other = client.get(f"/api/v1/projects/{second_id}/papers").json()["items"][0]
    assert client.delete("/api/v1/projects/1").status_code == 204
    library_pdf = client.get(f"/api/v1/library/{record_id}/pdf/{versions[0]['id']}")
    assert library_pdf.status_code == 200
    assert library_pdf.content == content
    assert client.get(f"/api/v1/library/{record_id + 100}/pdf/{versions[0]['id']}").status_code == 404
    result = client.get(f"/api/v1/projects/{second_id}/papers/{other['id']}/pdf")
    assert result.status_code == 200
    assert result.content == content


def test_replacing_pdf_keeps_other_project_version(db_session, client):
    record = LibraryRecord(title="Versions", title_norm="versions", doi="10.1234/versions")
    db_session.add(record)
    db_session.commit()
    record_id = record.id
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record_id]})
    first_paper = client.get("/api/v1/projects/1/papers").json()["items"][0]
    client.patch(f"/api/v1/projects/1/papers/{first_paper['id']}/screening",
                 json={"screening_status": "include"})
    old_pdf = b"%PDF-1.4\noriginal"
    new_pdf = b"%PDF-1.4\nreplacement"
    assert client.post(f"/api/v1/projects/1/papers/{first_paper['id']}/pdf",
                       files={"file": ("old.pdf", old_pdf, "application/pdf")}).status_code == 200
    project_id = client.post("/api/v1/projects", json={"name": "Second version"}).json()["id"]
    client.post(f"/api/v1/projects/{project_id}/library/add", json={"library_record_ids": [record_id]})
    second_paper = client.get(f"/api/v1/projects/{project_id}/papers").json()["items"][0]
    assert client.post(f"/api/v1/projects/1/papers/{first_paper['id']}/pdf",
                       files={"file": ("new.pdf", new_pdf, "application/pdf")}).status_code == 200
    assert client.get(f"/api/v1/projects/1/papers/{first_paper['id']}/pdf").content == new_pdf
    assert client.get(f"/api/v1/projects/{project_id}/papers/{second_paper['id']}/pdf").content == old_pdf
    assert len(client.get(f"/api/v1/library/{record_id}").json()["pdf_versions"]) == 2


def test_existing_library_link_is_recovered_idempotently(db_session, client):
    project = db_session.get(Project, 1)
    assert project is not None
    record = LibraryRecord(title="Old library item", title_norm="old library item")
    db_session.add(record)
    db_session.flush()
    db_session.add(ProjectPaperLink(project_id=project.id, library_record_id=record.id,
                                    screening_status="pending", source_origin="import"))
    db_session.commit()
    restore_review_papers(db_session)
    db_session.commit()
    restore_review_papers(db_session)
    db_session.commit()
    papers = client.get("/api/v1/projects/1/papers").json()["items"]
    assert [p["title"] for p in papers].count("Old library item") == 1


def test_dashboard_counts_distinct_no_doi_papers_with_same_title(db_session, client):
    from app.models import Paper

    record = LibraryRecord(title="Shared title", title_norm="shared title")
    db_session.add(record)
    db_session.commit()
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    db_session.add(Paper(project_id=1, title="Shared title", title_norm="shared title"))
    db_session.commit()
    dashboard = client.get("/api/v1/projects/1/dashboard").json()
    assert dashboard["total_papers"] == 2
    assert dashboard["pending_screening_count"] == 2


def test_update_library_metadata_updates_linked_review_paper(db_session, client):
    record = LibraryRecord(title="Placeholder", title_norm="placeholder")
    db_session.add(record)
    db_session.commit()
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    response = client.patch(f"/api/v1/library/{record.id}",
                            json={"title": "Correct title", "doi": "10.1234/correct"})
    assert response.status_code == 200
    result = client.get("/api/v1/projects/1/papers", params={"search": "10.1234/correct"}).json()
    assert result["total"] == 1
    assert result["items"][0]["title"] == "Correct title"
    invalid = client.patch(f"/api/v1/library/{record.id}", json={"doi": "invalid"})
    assert invalid.status_code == 422
    assert client.get(f"/api/v1/library/{record.id}").json()["doi"] == "10.1234/correct"
    assert client.get("/api/v1/projects/1/papers").json()["items"][0]["doi"] == "10.1234/correct"


def test_duplicate_project_retains_library_link_and_independent_decision(db_session, client):
    record = LibraryRecord(title="Cloned review", title_norm="cloned review", doi="10.1234/clone")
    db_session.add(record)
    db_session.commit()
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    paper = client.get("/api/v1/projects/1/papers").json()["items"][0]
    client.patch(f"/api/v1/projects/1/papers/{paper['id']}/screening",
                 json={"screening_status": "exclude", "screening_reason": "Old review"})
    clone_response = client.post("/api/v1/projects/1/duplicate",
                                 json={"name": "Copy", "include_papers": True})
    assert clone_response.status_code == 201
    clone_id = clone_response.json()["id"]
    details = client.get(f"/api/v1/library/{record.id}").json()
    assert {link["project_id"] for link in details["project_links"]} == {1, clone_id}
    cloned_paper = client.get(f"/api/v1/projects/{clone_id}/papers").json()["items"][0]
    assert cloned_paper["screening_reason"] == "Old review"
    client.patch(f"/api/v1/projects/{clone_id}/papers/{cloned_paper['id']}/screening",
                 json={"screening_status": "include"})
    links = client.get(f"/api/v1/library/{record.id}").json()["project_links"]
    assert {link["project_id"]: link["screening_status"] for link in links} == {1: "exclude", clone_id: "include"}


def test_duplicate_project_uses_same_pdf_version_and_reports_missing_consistently(db_session, client):
    from pathlib import Path

    record = LibraryRecord(title="Clone PDF", title_norm="clone pdf")
    db_session.add(record)
    db_session.commit()
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record.id]})
    paper_id = client.get("/api/v1/projects/1/papers").json()["items"][0]["id"]
    client.patch(f"/api/v1/projects/1/papers/{paper_id}/screening", json={"screening_status": "include"})
    pdf = b"%PDF-1.4\nshared version"
    assert client.post(f"/api/v1/projects/1/papers/{paper_id}/pdf",
                       files={"file": ("paper.pdf", pdf, "application/pdf")}).status_code == 200
    clone_id = client.post("/api/v1/projects/1/duplicate", json={"name": "PDF copy", "include_papers": True}).json()["id"]
    clone_paper = client.get(f"/api/v1/projects/{clone_id}/papers").json()["items"][0]
    version = client.get(f"/api/v1/library/{record.id}").json()["pdf_versions"][0]
    assert clone_paper["pdf_path"] == version["file_path"]
    assert client.get(f"/api/v1/projects/{clone_id}/papers/{clone_paper['id']}/pdf").content == pdf
    Path(version["file_path"]).unlink()
    dashboard = client.get(f"/api/v1/projects/{clone_id}/dashboard").json()
    papers = client.get(f"/api/v1/projects/{clone_id}/papers", params={"work_filter": "missing_pdf"}).json()
    assert dashboard["missing_pdf_count"] == papers["total"] == 1


def test_add_to_project_rolls_back_all_links_on_commit_failure(test_settings, monkeypatch):
    from app.db import Base, create_db_engine, create_session_factory
    from app.models import Paper
    from app.services.library import add_to_project
    import pytest

    engine = create_db_engine(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    sessions = create_session_factory(engine)
    try:
        with sessions() as db:
            project = Project(name="Atomic add")
            records = [LibraryRecord(title=f"Paper {i}", title_norm=f"paper {i}") for i in range(2)]
            db.add_all([project, *records])
            db.commit()
            project_id, record_ids = project.id, [record.id for record in records]
        with sessions() as db:
            monkeypatch.setattr(db, "commit", lambda: (_ for _ in ()).throw(RuntimeError("commit failed")))
            with pytest.raises(RuntimeError, match="commit failed"):
                add_to_project(db, project_id, record_ids)
            db.rollback()
        with sessions() as db:
            assert db.query(ProjectPaperLink).count() == 0
            assert db.query(Paper).count() == 0
    finally:
        engine.dispose()


def test_simultaneous_add_creates_one_link_and_one_review_paper(db_session, client):
    from concurrent.futures import ThreadPoolExecutor

    record = LibraryRecord(title="Concurrent review", title_norm="concurrent review", doi="10.1234/concurrent")
    db_session.add(record)
    db_session.commit()
    record_id = record.id
    def add():
        return client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record_id]})
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: add(), range(2)))
    assert all(response.status_code == 200 for response in responses)
    assert sum(response.json()["added_count"] for response in responses) == 1
    assert client.get("/api/v1/projects/1/papers").json()["total"] == 1
    assert len(client.get(f"/api/v1/library/{record_id}").json()["project_links"]) == 1


def test_restore_removed_paper_attaches_newly_available_library_pdf(db_session, client):
    record = LibraryRecord(title="Restorable PDF", title_norm="restorable pdf")
    db_session.add(record)
    db_session.commit()
    record_id = record.id
    client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record_id]})
    paper_id = client.get("/api/v1/projects/1/papers").json()["items"][0]["id"]
    client.patch(f"/api/v1/projects/1/papers/{paper_id}/screening", json={"screening_status": "include"})
    client.delete(f"/api/v1/projects/1/papers/{paper_id}")
    pdf = b"%PDF-1.4\nnew library version"
    upload = client.post(f"/api/v1/projects/1/imports/pdf?target_record_id={record_id}&add_to_project=false",
                         files={"file": ("paper.pdf", pdf, "application/pdf")})
    assert upload.status_code == 200
    restored = client.post("/api/v1/projects/1/library/add", json={"library_record_ids": [record_id], "restore_deleted": True})
    assert restored.json()["restored_count"] == 1
    assert client.get(f"/api/v1/projects/1/papers/{paper_id}/pdf").content == pdf
    assert client.get("/api/v1/projects/1/dashboard").json()["missing_pdf_count"] == 0
    assert client.get("/api/v1/projects/1/papers", params={"work_filter": "missing_pdf"}).json()["total"] == 0


def test_add_results_report_each_paper_including_missing(db_session, client):
    record = LibraryRecord(title="Available", title_norm="available")
    db_session.add(record)
    db_session.commit()
    response = client.post("/api/v1/projects/1/library/add",
                           json={"library_record_ids": [record.id, 999999, record.id]})
    assert response.status_code == 200
    assert [item["status"] for item in response.json()["results"]] == ["added", "error", "already_present"]
    assert client.get("/api/v1/projects/1/papers").json()["total"] == 1


def test_merge_same_project_retains_target_and_source_history(db_session, client):
    records = [
        LibraryRecord(title="Same study", title_norm="same study"),
        LibraryRecord(title="Same study revised", title_norm="same study revised"),
    ]
    db_session.add_all(records)
    db_session.commit()
    ids = [record.id for record in records]
    assert client.post("/api/v1/projects/1/library/add",
                       json={"library_record_ids": ids}).status_code == 200
    papers = client.get("/api/v1/projects/1/papers").json()["items"]
    by_title = {paper["title"]: paper for paper in papers}
    source = by_title["Same study revised"]
    target = by_title["Same study"]
    client.patch(f"/api/v1/projects/1/papers/{source['id']}/screening",
                 json={"screening_status": "exclude", "screening_reason": "Wrong population"})
    response = client.post("/api/v1/library/merge", json={"target_id": ids[0], "source_id": ids[1]})
    assert response.status_code == 200
    active = client.get("/api/v1/projects/1/papers").json()["items"]
    assert len(active) == 1
    assert active[0]["id"] == target["id"]
    db_session.expire_all()
    from app.models import Paper
    old = db_session.get(Paper, source["id"])
    assert old.deleted_at is not None
    assert old.screening_reason == "Wrong population"
    detail = client.get(f"/api/v1/library/{ids[0]}").json()
    history = detail["project_links"][0]["provenance"]
    assert any(item.get("merged_paper_id") == source["id"] and
               item.get("screening_reason") == "Wrong population" for item in history)
