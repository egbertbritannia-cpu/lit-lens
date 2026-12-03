"""Tests for library service and router."""
from fastapi.testclient import TestClient

from app.models import LibraryRecord, Project, ProjectPaperLink


def test_merge_preserves_doi_identity_and_import_history(db_session, client, tmp_path):
    from app.services.import_parser import preview_import
    from app.services.import_runner import create_or_update_library_record

    target = LibraryRecord(doi="10.1000/first", title="First", title_norm="first",
                           metadata_sources={"import_notes": [{"notes": "first"}]})
    source = LibraryRecord(doi="10.1000/second", title="Second", title_norm="second",
                           metadata_sources={"import_notes": [{"notes": "second"}]})
    db_session.add_all([target, source])
    db_session.commit()
    target_id, source_id = target.id, source.id
    assert client.post("/api/v1/library/merge", json={"target_id": target_id, "source_id": source_id}).status_code == 200
    db_session.expire_all()
    for params in ({"doi": "10.1000/second"}, {"q": "10.1000/second"}):
        response = client.get("/api/v1/library/search", params=params)
        assert [item["id"] for item in response.json()["items"]] == [target_id]
    csv_path = tmp_path / "aliases.csv"
    csv_path.write_text("Title,DOI\nAgain,10.1000/second\n", encoding="utf-8")
    preview = preview_import(db_session, csv_path)
    assert preview.preview_rows[0]["status"] == "matched"
    record, created = create_or_update_library_record(db_session, {"doi": "10.1000/second", "title": "Again"})
    assert not created and record.id == target_id
    assert [item["notes"] for item in record.metadata_sources["import_notes"]] == ["first", "second"]


def test_merge_into_record_without_doi(db_session, client):
    target = LibraryRecord(title="Target", title_norm="target")
    source = LibraryRecord(doi="10.1000/source", title="Source", title_norm="source")
    db_session.add_all([target, source])
    db_session.commit()
    target_id, source_id = target.id, source.id
    response = client.post("/api/v1/library/merge", json={"target_id": target_id, "source_id": source_id})
    assert response.status_code == 200
    assert client.get(f"/api/v1/library/{target_id}").json()["doi"] == "10.1000/source"


def test_merge_preserves_decision_about_third_record(db_session, client):
    records = [LibraryRecord(title="Similar title", title_norm="similar title") for _ in range(3)]
    db_session.add_all(records)
    db_session.commit()
    target, source, other = [record.id for record in records]
    assert client.post("/api/v1/library/duplicates/dismiss", json={"record_a_id": source, "record_b_id": other}).status_code == 200
    assert client.post("/api/v1/library/merge", json={"target_id": target, "source_id": source}).status_code == 200
    response = client.get("/api/v1/library/duplicates/pending")
    assert response.json()["total"] == 0


def test_merge_doi_alias_does_not_double_count_linked_paper(db_session, client):
    project_id = client.post("/api/v1/projects", json={"name": "Alias metrics"}).json()["id"]
    target = LibraryRecord(doi="10.1000/primary", title="Primary", title_norm="primary")
    source = LibraryRecord(doi="10.1000/alias", title="Alias", title_norm="alias")
    db_session.add_all([target, source])
    db_session.commit()
    target_id, source_id = target.id, source.id
    assert client.post(f"/api/v1/projects/{project_id}/library/add", json={"library_record_ids": [source_id]}).status_code == 200
    assert client.post("/api/v1/library/merge", json={"target_id": target_id, "source_id": source_id}).status_code == 200
    dashboard = client.get(f"/api/v1/projects/{project_id}/dashboard").json()
    assert dashboard["total_papers"] == 1
    assert dashboard["pending_screening_count"] == 1


def test_search_library_by_doi(db_session, client: TestClient):
    """Test searching library by DOI."""
    # Setup: Create library records
    rec1 = LibraryRecord(
        doi="10.1000/test1",
        title="Machine Learning Paper",
        title_norm="machine learning paper",
        year=2023,
        authors=["Smith J"],
        citations=100
    )
    rec2 = LibraryRecord(
        doi="10.1000/test2",
        title="Deep Learning Survey",
        title_norm="deep learning survey",
        year=2024,
        authors=["Jones A"],
        citations=50
    )
    db_session.add_all([rec1, rec2])
    db_session.commit()
    
    # Search by DOI
    response = client.get("/api/v1/library/search?doi=10.1000/test1")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["doi"] == "10.1000/test1"
    assert data["items"][0]["title"] == "Machine Learning Paper"


def test_search_library_by_title(db_session, client: TestClient):
    """Test searching library by title keyword."""
    rec1 = LibraryRecord(
        doi="10.1000/test1",
        title="Machine Learning in Healthcare",
        title_norm="machine learning in healthcare",
        year=2023
    )
    rec2 = LibraryRecord(
        doi="10.1000/test2",
        title="Deep Learning for Image Processing",
        title_norm="deep learning for image processing",
        year=2024
    )
    rec3 = LibraryRecord(
        doi="10.1000/test3",
        title="Natural Language Processing",
        title_norm="natural language processing",
        year=2022
    )
    db_session.add_all([rec1, rec2, rec3])
    db_session.commit()
    
    # Search by title
    response = client.get("/api/v1/library/search?q=learning")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    titles = [item["title"] for item in data["items"]]
    assert "Machine Learning in Healthcare" in titles
    assert "Deep Learning for Image Processing" in titles


def test_search_library_by_author(db_session, client: TestClient):
    db_session.add(LibraryRecord(title="A study", title_norm="a study", authors=["Nguyễn Lan", "Maria Smith"]))
    db_session.commit()
    response = client.get("/api/v1/library/search", params={"q": "Smith"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    response = client.get("/api/v1/library/search", params={"q": "Nguyễn"})
    assert response.json()["total"] == 1


def test_search_library_with_filters(db_session, client: TestClient):
    """Test searching library with year and citation filters."""
    rec1 = LibraryRecord(
        doi="10.1000/test1",
        title="Paper 1",
        title_norm="paper 1",
        year=2020,
        citations=10
    )
    rec2 = LibraryRecord(
        doi="10.1000/test2",
        title="Paper 2",
        title_norm="paper 2",
        year=2022,
        citations=100
    )
    rec3 = LibraryRecord(
        doi="10.1000/test3",
        title="Paper 3",
        title_norm="paper 3",
        year=2024,
        citations=200
    )
    db_session.add_all([rec1, rec2, rec3])
    db_session.commit()
    
    # Filter by year and citations
    response = client.get("/api/v1/library/search?year_from=2022&min_citations=50")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    titles = [item["title"] for item in data["items"]]
    assert "Paper 2" in titles
    assert "Paper 3" in titles


def test_add_to_project_creates_link(db_session, client: TestClient):
    """Test adding library record to project creates a link."""
    # Setup
    project = Project(name="Test Project")
    db_session.add(project)
    db_session.flush()
    
    record = LibraryRecord(
        doi="10.1000/test",
        title="Test Paper",
        title_norm="test paper",
        year=2023
    )
    db_session.add(record)
    db_session.commit()
    
    # Add to project
    response = client.post(
        f"/api/v1/projects/{project.id}/library/add",
        json={"library_record_ids": [record.id]}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["added_count"] == 1
    assert data["skipped_count"] == 0
    
    # Verify link created
    link = db_session.query(ProjectPaperLink).filter_by(
        project_id=project.id,
        library_record_id=record.id
    ).one()
    assert link.screening_status == "pending"


def test_add_to_project_idempotent(db_session, client: TestClient):
    """Test adding same record multiple times is idempotent."""
    project = Project(name="Test Project")
    db_session.add(project)
    db_session.flush()
    
    record = LibraryRecord(
        doi="10.1000/test",
        title="Test Paper",
        title_norm="test paper",
        year=2023
    )
    db_session.add(record)
    db_session.commit()
    
    # Add first time
    response1 = client.post(
        f"/api/v1/projects/{project.id}/library/add",
        json={"library_record_ids": [record.id]}
    )
    assert response1.status_code == 200
    assert response1.json()["added_count"] == 1
    
    # Add second time - should skip
    response2 = client.post(
        f"/api/v1/projects/{project.id}/library/add",
        json={"library_record_ids": [record.id]}
    )
    assert response2.status_code == 200
    assert response2.json()["added_count"] == 0
    assert response2.json()["skipped_count"] == 1
    
    # Verify only one link exists
    links = db_session.query(ProjectPaperLink).filter_by(
        project_id=project.id,
        library_record_id=record.id
    ).all()
    assert len(links) == 1


def test_add_multiple_records_to_project(db_session, client: TestClient):
    """Test bulk adding multiple records to project."""
    project = Project(name="Test Project")
    db_session.add(project)
    db_session.flush()
    
    rec1 = LibraryRecord(doi="10.1000/1", title="Paper 1", title_norm="paper 1")
    rec2 = LibraryRecord(doi="10.1000/2", title="Paper 2", title_norm="paper 2")
    rec3 = LibraryRecord(doi="10.1000/3", title="Paper 3", title_norm="paper 3")
    db_session.add_all([rec1, rec2, rec3])
    db_session.commit()
    
    # Add all three
    response = client.post(
        f"/api/v1/projects/{project.id}/library/add",
        json={"library_record_ids": [rec1.id, rec2.id, rec3.id]}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["added_count"] == 3
    
    # Verify all links created
    links = db_session.query(ProjectPaperLink).filter_by(
        project_id=project.id
    ).all()
    assert len(links) == 3


def test_merge_duplicate_records(db_session, client: TestClient):
    """Test merging two duplicate library records."""
    # Two records selected for manual merge.
    rec1 = LibraryRecord(
        doi="10.1000/test2",
        title="Original Title",
        title_norm="original title",
        year=2023,
        citations=50,
        authors=["Smith J"]
    )
    rec2 = LibraryRecord(
        doi="10.1000/test",
        title="Duplicate Title",
        title_norm="duplicate title",
        year=2024,  # Conflict
        citations=100,  # Higher
        authors=["Jones A", "Smith J"]  # More complete
    )
    db_session.add_all([rec1, rec2])
    db_session.commit()
    
    # Store IDs before merge
    rec1_id = rec1.id
    rec2_id = rec2.id
    
    # Merge rec2 into rec1
    response = client.post(
        f"/api/v1/library/merge",
        json={
            "target_id": rec1_id,
            "source_id": rec2_id
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["merged_record"]["id"] == rec1_id
    assert data["merged_record"]["citations"] == 100  # Max
    assert len(data["merged_record"]["authors"]) == 2  # More complete
    
    # Verify source record is deleted
    db_session.expunge_all()  # Remove all objects from session
    deleted_rec = db_session.query(LibraryRecord).filter_by(id=rec2_id).first()
    assert deleted_rec is None
    
    # Verify merged record updated
    merged = db_session.query(LibraryRecord).filter_by(id=rec1_id).one()
    assert merged.citations == 100
    assert "Jones A" in merged.authors


def test_merge_updates_project_links(db_session, client: TestClient):
    """Test merging updates all project links to point to target record."""
    project1 = Project(name="Project 1")
    project2 = Project(name="Project 2")
    db_session.add_all([project1, project2])
    db_session.flush()
    
    rec1 = LibraryRecord(doi="10.1000/1", title="Record 1", title_norm="record 1")
    rec2 = LibraryRecord(doi="10.1000/2", title="Record 2", title_norm="record 2")
    db_session.add_all([rec1, rec2])
    db_session.flush()
    
    # Project 1 links to rec1, Project 2 links to rec2
    link1 = ProjectPaperLink(
        project_id=project1.id,
        library_record_id=rec1.id,
        screening_status="included"
    )
    link2 = ProjectPaperLink(
        project_id=project2.id,
        library_record_id=rec2.id,
        screening_status="excluded"
    )
    db_session.add_all([link1, link2])
    db_session.commit()
    
    # Store ID before merge
    rec2_id = rec2.id
    
    # Merge rec2 into rec1
    response = client.post(
        f"/api/v1/library/merge",
        json={"target_id": rec1.id, "source_id": rec2_id}
    )
    assert response.status_code == 200
    
    # Refresh session to see merged changes
    db_session.expire_all()
    
    # Verify both projects now link to rec1
    links = db_session.query(ProjectPaperLink).filter_by(
        library_record_id=rec1.id
    ).all()
    assert len(links) == 2
    
    # Verify no links to rec2 (use stored ID)
    old_links = db_session.query(ProjectPaperLink).filter_by(
        library_record_id=rec2_id
    ).all()
    assert len(old_links) == 0


def test_find_duplicate_suspects(db_session, client: TestClient):
    """Test finding potential duplicate records by similarity."""
    rec1 = LibraryRecord(
        title="Machine Learning for Healthcare",
        title_norm="machine learning for healthcare",
        year=2023
    )
    rec2 = LibraryRecord(
        title="Machine Learning in Healthcare Applications",
        title_norm="machine learning in healthcare applications",
        year=2023
    )
    rec3 = LibraryRecord(
        title="Completely Different Paper",
        title_norm="completely different paper",
        year=2023
    )
    db_session.add_all([rec1, rec2, rec3])
    db_session.commit()
    
    # Find duplicates for rec1
    response = client.get(f"/api/v1/library/{rec1.id}/duplicates")
    assert response.status_code == 200
    data = response.json()
    
    # Should find rec2 as similar, not rec3
    assert len(data["suspects"]) >= 1
    suspect_ids = [s["id"] for s in data["suspects"]]
    assert rec2.id in suspect_ids
    assert rec3.id not in suspect_ids


def test_library_detail_patch_and_404_app_error(db_session, client: TestClient):
    """Test GET/PATCH /api/v1/library/{record_id} and AppError contract on 404."""
    rec = LibraryRecord(
        doi=None,
        title="Loose Placeholder",
        title_norm="loose placeholder",
    )
    db_session.add(rec)
    db_session.commit()

    missing_resp = client.get("/api/v1/library/999999")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "LIBRARY_RECORD_NOT_FOUND"

    patch_resp = client.patch(
        f"/api/v1/library/{rec.id}",
        json={
            "title": "Updated Clinical AI Study",
            "doi": "https://doi.org/10.1000/Updated.DOI",
            "year": 2025,
            "authors": ["Nguyen A", "Tran B"],
        },
    )
    assert patch_resp.status_code == 200
    body = patch_resp.json()
    assert body["title"] == "Updated Clinical AI Study"
    assert body["doi"] == "10.1000/updated.doi"
    assert body["year"] == 2025
    assert body["authors"] == ["Nguyen A", "Tran B"]


def test_search_library_project_and_has_pdf_filters(db_session, client: TestClient, test_settings):
    """Test project_id, has_pdf, and normalized DOI filters on /library/search."""
    from app.models import LibraryPdfVersion

    proj = Project(name="Filter Project")
    db_session.add(proj)
    db_session.flush()

    rec_with_pdf = LibraryRecord(doi="10.1000/pdf1", title="PDF Paper", title_norm="pdf paper")
    rec_no_pdf = LibraryRecord(doi="10.1000/nopdf", title="No PDF Paper", title_norm="no pdf paper")
    db_session.add_all([rec_with_pdf, rec_no_pdf])
    db_session.flush()

    pdf_file = test_settings.data_dir / "1_v1.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\ncontent")
    db_session.add(
        LibraryPdfVersion(
            library_record_id=rec_with_pdf.id,
            version=1,
            file_path=str(pdf_file),
            file_hash="abc123",
            file_size_bytes=16,
        )
    )
    db_session.add(
        ProjectPaperLink(
            project_id=proj.id,
            library_record_id=rec_with_pdf.id,
            screening_status="pending",
        )
    )
    db_session.commit()

    resp_pdf = client.get("/api/v1/library/search?has_pdf=true")
    assert resp_pdf.status_code == 200
    assert resp_pdf.json()["total"] == 1
    assert resp_pdf.json()["items"][0]["id"] == rec_with_pdf.id
    assert resp_pdf.json()["items"][0]["has_pdf"] is True

    resp_proj = client.get(f"/api/v1/library/search?project_id={proj.id}")
    assert resp_proj.status_code == 200
    assert resp_proj.json()["total"] == 1
    assert resp_proj.json()["items"][0]["project_count"] == 1

    resp_doi = client.get("/api/v1/library/search?doi=https://doi.org/10.1000/PDF1")
    assert resp_doi.status_code == 200
    assert resp_doi.json()["total"] == 1

    pdf_file.unlink()
    assert client.get("/api/v1/library/search?has_pdf=true").json()["total"] == 0
    missing = client.get("/api/v1/library/search?has_pdf=false").json()
    assert missing["total"] == 2
    assert client.get(f"/api/v1/library/{rec_with_pdf.id}").json()["has_pdf"] is False


def test_add_to_project_soft_delete_restore_and_dismiss_duplicates(db_session, client: TestClient):
    """Test soft-delete restore flow and duplicate dismissal/pending endpoints."""
    from datetime import UTC, datetime

    proj = Project(name="Restore Project")
    db_session.add(proj)
    db_session.flush()

    rec1 = LibraryRecord(
        doi="10.1000/a",
        title="Deep Learning Sepsis Prediction",
        title_norm="deep learning sepsis prediction",
        year=2024,
    )
    rec2 = LibraryRecord(
        doi="10.1000/b",
        title="Deep Learning Sepsis Predictions",
        title_norm="deep learning sepsis predictions",
        year=2024,
    )
    db_session.add_all([rec1, rec2])
    db_session.flush()

    db_session.add(
        ProjectPaperLink(
            project_id=proj.id,
            library_record_id=rec1.id,
            screening_status="include",
            screening_reason="Matched criteria",
            deleted_at=datetime.now(UTC),
        )
    )
    db_session.commit()

    # Without restore_deleted -> reports restorable_items
    resp_check = client.post(
        f"/api/v1/projects/{proj.id}/library/add",
        json={"library_record_ids": [rec1.id], "restore_deleted": False},
    )
    assert resp_check.status_code == 200
    assert resp_check.json()["added_count"] == 0
    assert len(resp_check.json()["restorable_items"]) == 1
    assert resp_check.json()["restorable_items"][0]["prior_screening_status"] == "include"

    # With restore_deleted=True -> restores keeping prior decision
    resp_restore = client.post(
        f"/api/v1/projects/{proj.id}/library/add",
        json={"library_record_ids": [rec1.id], "restore_deleted": True},
    )
    assert resp_restore.status_code == 200
    assert resp_restore.json()["restored_count"] == 1

    # Self-merge guard
    bad_merge = client.post(
        "/api/v1/library/merge",
        json={"target_id": rec1.id, "source_id": rec1.id},
    )
    assert bad_merge.status_code == 422
    assert bad_merge.json()["code"] == "INVALID_MERGE"

    # Pending duplicates includes (rec1, rec2)
    pending_before = client.get("/api/v1/library/duplicates/pending")
    assert pending_before.status_code == 200
    assert pending_before.json()["total"] == 1

    # Dismiss pair -> excluded from pending and record duplicates
    dismiss = client.post(
        "/api/v1/library/duplicates/dismiss",
        json={"record_a_id": rec2.id, "record_b_id": rec1.id},
    )
    assert dismiss.status_code == 200
    assert dismiss.json()["record_a_id"] == min(rec1.id, rec2.id)
    assert dismiss.json()["decision"] == "separate"

    pending_after = client.get("/api/v1/library/duplicates/pending")
    assert pending_after.status_code == 200
    assert pending_after.json()["total"] == 0

    # Merge distinct DOIs preserves alternate_dois
    merge_resp = client.post(
        "/api/v1/library/merge",
        json={"target_id": rec1.id, "source_id": rec2.id},
    )
    assert merge_resp.status_code == 200
    detail = client.get(f"/api/v1/library/{rec1.id}").json()
    assert "10.1000/b" in detail["alternate_dois"]

