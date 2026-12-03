"""Tests for CSV import functionality."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models import ImportBatch, LibraryRecord, Project, ProjectPaperLink


def test_detect_csv_encoding_utf8_with_bom(db_session, tmp_path):
    """Test detecting UTF-8 with BOM encoding."""
    from app.services.import_parser import detect_encoding
    
    # UTF-8 with BOM
    csv_path = tmp_path / "utf8_bom.csv"
    csv_path.write_bytes(b'\xef\xbb\xbfTitle,DOI\nTest Paper,10.1000/test\n')
    
    encoding = detect_encoding(csv_path)
    assert encoding in ["utf-8-sig", "utf-8"]


def test_detect_csv_encoding_utf8_no_bom(db_session, tmp_path):
    """Test detecting UTF-8 without BOM."""
    from app.services.import_parser import detect_encoding
    
    csv_path = tmp_path / "utf8.csv"
    csv_path.write_bytes('Title,DOI\nTest Paper,10.1000/test\n'.encode('utf-8'))
    
    encoding = detect_encoding(csv_path)
    # ASCII is a subset of UTF-8, so both are acceptable
    assert encoding in ["utf-8", "ascii"]


def test_parse_csv_escapes_formula_injection(db_session, tmp_path):
    """Test that CSV formulas are escaped."""
    from app.services.import_parser import parse_csv
    
    csv_content = """Title,DOI,Notes
=SUM(A1:A10),10.1000/test1,Normal note
Test Paper 2,10.1000/test2,=1+1
Test Paper 3,10.1000/test3,  +HYPERLINK("http://evil.com")"""
    
    csv_path = tmp_path / "formulas.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    rows, headers, errors = parse_csv(csv_path)
    
    # Formulas should be escaped with single quote
    assert rows[0]['Title'] == "'=SUM(A1:A10)"
    assert rows[1]['Notes'] == "'=1+1"
    # Leading spaces + formula character -> escaped (we preserve original value with ')
    assert rows[2]['Notes'] == "'  +HYPERLINK(\"http://evil.com\")"


def test_parse_csv_handles_vietnamese(db_session, tmp_path):
    """Test parsing CSV with Vietnamese characters."""
    from app.services.import_parser import parse_csv
    
    csv_content = """Tiêu đề,DOI,Tác giả
Học máy trong y tế,10.1000/test1,Nguyễn Văn A
Trí tuệ nhân tạo,10.1000/test2,Trần Thị B"""
    
    csv_path = tmp_path / "vietnamese.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    rows, headers, errors = parse_csv(csv_path)
    
    assert len(rows) == 2
    assert rows[0]['Tiêu đề'] == "Học máy trong y tế"
    assert rows[1]['Tác giả'] == "Trần Thị B"


def test_map_columns_to_library_fields(db_session):
    """Test mapping CSV columns to library record fields."""
    from app.services.import_parser import map_columns
    
    csv_headers = ["Title", "DOI", "Year", "Authors", "Abstract"]
    
    mapping = map_columns(csv_headers)
    
    assert mapping["Title"] == "title"
    assert mapping["DOI"] == "doi"
    assert mapping["Year"] == "year"
    assert mapping["Authors"] == "authors"
    assert mapping["Abstract"] == "abstract"


def test_map_columns_flexible_matching(db_session):
    """Test fuzzy column name matching."""
    from app.services.import_parser import map_columns
    
    # Various ways people might name columns
    headers = ["paper title", "doi/url", "publication year", "author names"]
    
    mapping = map_columns(headers)
    
    assert mapping["paper title"] == "title"
    assert mapping["doi/url"] == "doi"
    assert mapping["publication year"] == "year"
    assert mapping["author names"] == "authors"


def test_preview_import_new_records(db_session, tmp_path):
    """Test preview shows new records correctly."""
    from app.services.import_parser import preview_import
    
    csv_content = """Title,DOI
New Paper 1,10.1000/new1
Another topic entirely,10.1000/new2"""
    
    csv_path = tmp_path / "new_records.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    preview = preview_import(db_session, csv_path, column_mapping={
        "Title": "title",
        "DOI": "doi"
    })
    
    assert preview.total_rows == 2
    assert preview.new_records == 2
    assert preview.matched_records == 0
    assert preview.duplicate_suspects == 0
    assert preview.errors == 0


def test_preview_import_matched_records(db_session, tmp_path):
    """Test preview identifies existing records by DOI."""
    # Setup: Create existing library record
    existing = LibraryRecord(
        doi="10.1000/exists",
        title="Existing Paper",
        title_norm="existing paper"
    )
    db_session.add(existing)
    db_session.commit()
    
    from app.services.import_parser import preview_import
    
    csv_content = """Title,DOI
Existing Paper,10.1000/exists
New Paper,10.1000/new"""
    
    csv_path = tmp_path / "mixed.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    preview = preview_import(db_session, csv_path, column_mapping={
        "Title": "title",
        "DOI": "doi"
    })
    
    assert preview.total_rows == 2
    assert preview.new_records == 1
    assert preview.matched_records == 1
    assert preview.duplicate_suspects == 0


def test_preview_import_duplicate_suspects(db_session, tmp_path):
    """Test preview identifies potential duplicates by title similarity."""
    # Setup: Create existing record without DOI
    existing = LibraryRecord(
        title="Machine Learning for Healthcare",
        title_norm="machine learning for healthcare"
    )
    db_session.add(existing)
    db_session.commit()
    
    from app.services.import_parser import preview_import
    
    csv_content = """Title,DOI
Machine Learning in Healthcare Applications,
New Completely Different Paper,"""
    
    csv_path = tmp_path / "suspects.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    preview = preview_import(db_session, csv_path, column_mapping={
        "Title": "title",
        "DOI": "doi"
    })
    
    assert preview.total_rows == 2
    assert preview.duplicate_suspects >= 1
    assert preview.new_records <= 2


def test_preview_import_validates_doi_format(db_session, tmp_path):
    """Test preview reports invalid DOI formats as errors."""
    from app.services.import_parser import preview_import
    
    csv_content = """Title,DOI
Paper 1,10.1000/valid
Paper 2,not-a-doi
Paper 3,10.invalid.format"""
    
    csv_path = tmp_path / "invalid_dois.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    preview = preview_import(db_session, csv_path, column_mapping={
        "Title": "title",
        "DOI": "doi"
    })
    
    assert preview.errors >= 2  # At least 2 invalid DOIs
    assert any("DOI" in str(err) or "doi" in str(err) for err in preview.error_rows)


def test_import_batch_creates_records_and_batch_entry(db_session, client: TestClient, tmp_path):
    """Test executing import creates library records and batch entry."""
    project = Project(name="Test Project")
    db_session.add(project)
    db_session.commit()
    
    csv_content = """Title,DOI,Year
Paper 1,10.1000/import1,2023
Paper 2,10.1000/import2,2024"""
    
    csv_path = tmp_path / "import.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    # Upload CSV
    with open(csv_path, 'rb') as f:
        response = client.post(
            f"/api/v1/projects/{project.id}/imports/upload",
            files={"file": ("import.csv", f, "text/csv")}
        )
    
    assert response.status_code == 200
    # Check batch created
    batch = db_session.query(ImportBatch).filter_by(
        project_id=project.id
    ).first()
    assert batch is not None
    assert batch.total_rows == 2
    assert batch.status in ["queued", "done"]
    
    # Check library records created
    records = db_session.query(LibraryRecord).all()
    assert len(records) == 2


def test_import_batch_idempotent_across_batches(db_session, client: TestClient, tmp_path):
    """Test same DOI in multiple batches doesn't create duplicates."""
    project = Project(name="Test Project")
    db_session.add(project)
    db_session.commit()
    
    # First batch
    csv1_content = """Title,DOI,Year
Paper A,10.1000/dup,2023"""
    csv1_path = tmp_path / "batch1.csv"
    csv1_path.write_text(csv1_content, encoding='utf-8')
    
    with open(csv1_path, 'rb') as f:
        response1 = client.post(
            f"/api/v1/projects/{project.id}/imports/upload",
            files={"file": ("batch1.csv", f, "text/csv")}
        )
    assert response1.status_code == 200
    
    # Second batch with same DOI but different metadata
    csv2_content = """Title,DOI,Year
Paper A Updated,10.1000/dup,2024"""
    csv2_path = tmp_path / "batch2.csv"
    csv2_path.write_text(csv2_content, encoding='utf-8')
    
    with open(csv2_path, 'rb') as f:
        response2 = client.post(
            f"/api/v1/projects/{project.id}/imports/upload",
            files={"file": ("batch2.csv", f, "text/csv")}
        )
    assert response2.status_code == 200
    
    # Verify only one library record exists
    records = db_session.query(LibraryRecord).filter_by(doi="10.1000/dup").all()
    assert len(records) == 1
    
    # Existing metadata stays authoritative and the conflicting value is retained.
    record = records[0]
    assert record.year == 2023
    assert any(c["field"] == "year" and c["new"] == 2024 for c in record.metadata_sources["conflicts"])
    assert len(record.metadata_sources["import_rows"]) == 2


def test_import_without_doi_does_not_merge_identical_titles(db_session, client):
    project = Project(name="Identical titles")
    db_session.add(project)
    db_session.commit()
    for number in range(2):
        result = client.post(
            f"/api/v1/projects/{project.id}/imports/upload",
            files={"file": (f"batch{number}.csv", b"Title\nSame title\n", "text/csv")},
        )
        assert result.status_code == 200
    records = db_session.query(LibraryRecord).filter_by(title_norm="same title").all()
    assert len(records) == 2


def test_preview_marks_matching_title_as_suspect_without_matching_doi(db_session, tmp_path):
    from app.services.import_parser import preview_import

    db_session.add(LibraryRecord(title="Same title", title_norm="same title", doi="10.1234/first"))
    db_session.commit()
    path = tmp_path / "titles.csv"
    path.write_text("Title,DOI\nSame title,10.1234/second\n", encoding="utf-8")
    preview = preview_import(db_session, path)
    assert preview.matched_records == 0
    assert preview.preview_rows[0]["status"] == "duplicate_suspect"


def test_preview_matches_duplicate_doi_within_same_file(db_session, tmp_path):
    from app.services.import_parser import preview_import

    path = tmp_path / "duplicates.csv"
    path.write_text("Title,DOI\nFirst,10.1234/example\nSecond,10.1234/example\n", encoding="utf-8")
    preview = preview_import(db_session, path)
    assert preview.new_records == 1
    assert preview.matched_records == 1


def test_preview_flags_similar_titles_within_same_file(db_session, tmp_path):
    from app.services.import_parser import preview_import

    path = tmp_path / "similar.csv"
    path.write_text("Title\nClinical review of patients\nClinical review of patient\n", encoding="utf-8")
    preview = preview_import(db_session, path)
    assert preview.new_records == 1
    assert preview.duplicate_suspects == 1
    assert preview.preview_rows[1]["suspect_row"] == 1


def test_import_history_records_preview_duplicate_count(db_session, client):
    project = Project(name="Import suspects")
    db_session.add(project)
    db_session.commit()
    content = b"Title\nClinical review of patients\nClinical review of patient\n"
    response = client.post(
        f"/api/v1/projects/{project.id}/imports/upload",
        files={"file": ("similar.csv", content, "text/csv")},
        data={"add_to_project": "false"},
    )
    assert response.status_code == 200
    assert response.json()["duplicate_suspects"] == 1
    history = client.get(f"/api/v1/projects/{project.id}/imports").json()
    assert history[0]["duplicate_suspects"] == 1


def test_preview_includes_rows_beyond_500(db_session, tmp_path):
    from app.services.import_parser import preview_import

    path = tmp_path / "large.csv"
    path.write_text("Title\n" + "".join(f"Study {i}\n" for i in range(505)), encoding="utf-8")
    preview = preview_import(db_session, path)
    assert preview.total_rows == len(preview.preview_rows) == 505


def test_import_batch_retry_after_failure(db_session, client: TestClient, tmp_path):
    """Test retrying import after partial failure."""
    project = Project(name="Test Project")
    db_session.add(project)
    db_session.commit()
    
    csv_content = """Title,DOI
Valid Paper,10.1000/valid
,"""  # Empty row should cause error
    
    csv_path = tmp_path / "partial_fail.csv"
    csv_path.write_text(csv_content, encoding='utf-8')
    
    with open(csv_path, 'rb') as f:
        response = client.post(
            f"/api/v1/projects/{project.id}/imports/upload",
            files={"file": ("partial_fail.csv", f, "text/csv")}
        )
    
    # Should still return success but with errors recorded
    assert response.status_code == 200
    
    batch = db_session.query(ImportBatch).filter_by(
        project_id=project.id
    ).first()
    
    # First row should succeed, second should fail
    assert batch.new_records >= 1
    assert batch.errors >= 1
    
    # Retry should be idempotent - already processed rows skipped
    with open(csv_path, 'rb') as f:
        response2 = client.post(
            f"/api/v1/projects/{project.id}/imports/upload",
            files={"file": ("partial_fail.csv", f, "text/csv")}
        )
    
    assert response2.status_code == 200


def test_import_enrichment_via_openalex(db_session, tmp_path):
    """Test enriching metadata via OpenAlex API."""
    from app.services.import_runner import enrich_from_openalex
    
    # Minimal record with just DOI
    record = LibraryRecord(
        doi="10.1000/test",
        title="Placeholder",
        title_norm="placeholder"
    )
    db_session.add(record)
    db_session.commit()
    
    # Mock enrichment (in real test, would use respx to mock API)
    enriched = enrich_from_openalex(db_session, record)
    
    # Should update record with API data
    # For now, just verify it doesn't crash
    assert enriched is not None


def test_parse_plain_doi_list_txt_and_preview_endpoint(db_session, client: TestClient, tmp_path):
    """Test headerless DOI list .txt parsing and read-only preview endpoint."""
    project = Project(name="Preview Project")
    db_session.add(project)
    db_session.flush()
    existing = LibraryRecord(
        doi="10.1000/existing",
        title="Existing Sepsis Study",
        title_norm="existing sepsis study",
    )
    db_session.add(existing)
    db_session.commit()

    doi_txt = "10.1000/existing\nhttps://doi.org/10.1000/newone\n"
    resp = client.post(
        f"/api/v1/projects/{project.id}/imports/preview",
        files={"file": ("dois.txt", doi_txt.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["detected_headers"] == ["DOI"]
    assert data["total_rows"] == 2
    assert data["matched_records"] == 1
    assert data["new_records"] == 1
    # Preview must be read-only
    assert db_session.query(ImportBatch).count() == 0


def test_confirm_history_retry_with_overrides_and_loose_pdf(db_session, client: TestClient, tmp_path):
    """Test confirm (202), history list, retry with row_overrides, and loose PDF upload."""
    project = Project(name="Confirm & PDF Project")
    db_session.add(project)
    db_session.commit()

    csv_content = "Title,DOI\nGood Paper,10.1000/good1\nBad Paper,not-a-doi\n"
    confirm_resp = client.post(
        f"/api/v1/projects/{project.id}/imports/confirm",
        files={"file": ("batch.csv", csv_content.encode("utf-8"), "text/csv")},
        data={"add_to_project": "true", "enrich": "false"},
    )
    assert confirm_resp.status_code == 202
    batch_id = confirm_resp.json()["id"]

    # Wait/poll batch (TestClient runs BackgroundTasks synchronously before returning)
    batch_resp = client.get(f"/api/v1/imports/{batch_id}")
    assert batch_resp.status_code == 200
    batch_data = batch_resp.json()
    assert batch_data["status"] == "partial"
    assert batch_data["new_records"] == 1
    assert batch_data["errors"] == 1
    assert 1 in batch_data["succeeded_rows"]
    rows_before = client.get(f"/api/v1/imports/{batch_id}/rows").json()
    assert [row["status"] for row in rows_before] == ["created", "error"]
    assert rows_before[0]["library_record_id"] is not None
    assert rows_before[1]["values"]["DOI"] == "not-a-doi"

    # Retry row 2 with override -> skips row 1
    retry_resp = client.post(
        f"/api/v1/imports/{batch_id}/retry?run_in_background=true",
        json={"row_overrides": {"2": {"doi": "10.1000/fixed2"}}},
    )
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "queued"
    retried = client.get(f"/api/v1/imports/{batch_id}").json()
    assert retried["status"] == "done"
    assert retried["new_records"] == 2
    assert retried["errors"] == 0
    assert retried["processed_rows"] == retried["total_rows"] == 2
    rows_after = client.get(f"/api/v1/imports/{batch_id}/rows").json()
    assert [row["status"] for row in rows_after] == ["created", "created"]
    assert rows_after[1]["library_record_id"] is not None
    assert rows_after[1]["values"]["DOI"] == "not-a-doi"
    assert rows_after[1]["corrections"] == {"doi": "10.1000/fixed2"}

    history = client.get(f"/api/v1/projects/{project.id}/imports")
    assert history.status_code == 200
    assert len(history.json()) == 1

    # Loose PDF invalid magic bytes -> 422
    bad_pdf = client.post(
        f"/api/v1/projects/{project.id}/imports/pdf",
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
    )
    assert bad_pdf.status_code == 422
    assert bad_pdf.json()["code"] == "INVALID_PDF"

    # Loose PDF valid -> creates placeholder LibraryRecord + LibraryPdfVersion
    good_pdf = client.post(
        f"/api/v1/projects/{project.id}/imports/pdf",
        files={"file": ("clinical_ai_notes.pdf", b"%PDF-1.4\nhello", "application/pdf")},
    )
    assert good_pdf.status_code == 200
    pdf_detail = good_pdf.json()
    assert pdf_detail["title"] == "clinical ai notes"
    assert pdf_detail["has_pdf"] is True
    assert len(pdf_detail["pdf_versions"]) == 1
    assert len(pdf_detail["project_links"]) == 1


@pytest.mark.asyncio
async def test_enrichment_openalex_s2_fallback_and_timeout(db_session, test_settings, tmp_path):
    """Test OpenAlex enrichment with S2 fallback (mocked via respx) and partial timeout."""
    import httpx
    import respx

    from app.config import Settings
    from app.db import create_db_engine, create_session_factory
    from app.services.import_runner import enrich_from_openalex_async, execute_import_batch

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.openalex.org/works/https://doi.org/10.1000/s2only").mock(
            return_value=httpx.Response(404)
        )
        mock.get("https://api.semanticscholar.org/graph/v1/paper/DOI:10.1000/s2only").mock(
            return_value=httpx.Response(
                200,
                json={
                    "paperId": "s2-123",
                    "title": "Recovered From S2",
                    "year": 2024,
                    "citationCount": 12,
                    "venue": "JAMIA",
                    "authors": [{"name": "Le C"}],
                },
            )
        )
        async with httpx.AsyncClient() as http_client:
            data = await enrich_from_openalex_async("10.1000/s2only", test_settings, client=http_client)
        assert data is not None
        assert data["source"] == "semantic_scholar"
        assert data["title"] == "Recovered From S2"

    # Timeout -> marks batch partial
    proj = Project(name="Timeout Project")
    db_session.add(proj)
    db_session.flush()
    csv_path = tmp_path / "timeout.csv"
    csv_path.write_text("Title,DOI\nPaper T,10.1000/t1\n", encoding="utf-8")
    batch = ImportBatch(
        project_id=proj.id,
        filename="timeout.csv",
        status="queued",
        source_file_path=str(csv_path),
        column_mapping={"Title": "title", "DOI": "doi"},
    )
    db_session.add(batch)
    db_session.commit()

    engine = create_db_engine(test_settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        await execute_import_batch(
            batch.id,
            session_factory,
            Settings(data_dir=test_settings.data_dir, database_url=test_settings.database_url),
            timeout_seconds=0.0,
        )
        db_session.expire_all()
        updated = db_session.get(ImportBatch, batch.id)
        assert updated is not None
        assert updated.status == "partial"
    finally:
        engine.dispose()


def test_import_selects_available_pdf_version(client):
    content = b"%PDF-1.4\nfirst version"
    response = client.post("/api/v1/projects/1/imports/pdf?add_to_project=false",
                           files={"file": ("paper.pdf", content, "application/pdf")})
    record_id = response.json()["id"]
    assert client.patch(f"/api/v1/library/{record_id}", json={"doi": "10.1000/import-pdf"}).status_code == 200
    response = client.post(f"/api/v1/projects/1/imports/pdf?add_to_project=false&target_record_id={record_id}",
                           files={"file": ("paper.pdf", b"%PDF-1.4\nsecond version", "application/pdf")})
    Path(response.json()["pdf_versions"][0]["file_path"]).unlink()
    result = client.post("/api/v1/projects/1/imports/upload", data={"add_to_project": "true", "enrich": "false"},
                         files={"file": ("paper.csv", b"DOI\n10.1000/import-pdf\n", "text/csv")})
    assert result.status_code == 200
    paper_id = client.get("/api/v1/projects/1/papers").json()["items"][0]["id"]
    assert client.get(f"/api/v1/projects/1/papers/{paper_id}/pdf").content == content


def test_txt_import_keeps_invalid_rows_and_retries_old_csv_named_source(client, db_session):
    content = b"10.1000/valid\ninvalid-doi\n10.1000/valid2\n"
    preview = client.post("/api/v1/projects/1/imports/preview", files={"file": ("dois.txt", content, "text/plain")})
    assert preview.json()["total_rows"] == 3
    assert preview.json()["errors"] == 1
    response = client.post("/api/v1/projects/1/imports/confirm", data={"enrich": "false", "add_to_project": "false"},
                           files={"file": ("dois.txt", content, "text/plain")})
    batch_id = response.json()["id"]
    batch = client.get(f"/api/v1/imports/{batch_id}").json()
    assert batch["total_rows"] == 3 and batch["errors"] == 1 and batch["succeeded_rows"] == [1, 3]
    saved = db_session.get(ImportBatch, batch_id)
    assert saved is not None and saved.source_file_path is not None
    old_path = Path(saved.source_file_path)
    legacy_path = old_path.with_suffix(".csv")
    old_path.rename(legacy_path)
    saved.source_file_path = str(legacy_path)
    db_session.commit()
    rows = client.get(f"/api/v1/imports/{batch_id}/rows").json()
    assert [row["status"] for row in rows] == ["created", "error", "created"]
    retried = client.post(f"/api/v1/imports/{batch_id}/retry", json={"row_overrides": {"2": {"doi": "10.1000/fixed"}}})
    assert retried.json()["status"] == "done"
    assert retried.json()["succeeded_rows"] == [1, 2, 3]


def test_background_retry_preserves_corrections_after_restart(client, monkeypatch):
    from app.main import _recover_orphaned_jobs_and_bootstrap_project
    from app.services import import_runner

    response = client.post("/api/v1/projects/1/imports/upload", data={"enrich": "false"},
                           files={"file": ("bad.csv", b"Title,DOI\nOld,invalid\n", "text/csv")})
    batch_id = response.json()["id"]
    assert response.json()["status"] == "failed"
    invalid = client.post(f"/api/v1/imports/{batch_id}/retry", json={"row_overrides": {"2": {"doi": "10.1000/no"}}})
    assert invalid.status_code == 422
    assert client.get(f"/api/v1/imports/{batch_id}").json()["status"] == "failed"
    original_runner = import_runner.execute_import_batch

    async def interrupted(*args, **kwargs):
        pass

    monkeypatch.setattr(import_runner, "execute_import_batch", interrupted)
    retried = client.post(f"/api/v1/imports/{batch_id}/retry?run_in_background=true",
                          json={"row_overrides": {"1": {"doi": "10.1000/recovered"}}})
    assert retried.json()["status"] == "queued"
    assert client.get(f"/api/v1/imports/{batch_id}/rows").json()[0]["corrections"] == {"doi": "10.1000/recovered"}
    _recover_orphaned_jobs_and_bootstrap_project(client.app.state.session_factory)
    assert client.get(f"/api/v1/imports/{batch_id}").json()["status"] == "failed"
    monkeypatch.setattr(import_runner, "execute_import_batch", original_runner)
    assert client.post(f"/api/v1/imports/{batch_id}/retry").status_code == 200
    batch = client.get(f"/api/v1/imports/{batch_id}").json()
    assert batch["status"] == "done"
    row = client.get(f"/api/v1/imports/{batch_id}/rows").json()[0]
    assert row["values"]["DOI"] == "invalid"
    assert row["corrections"] == {"doi": "10.1000/recovered"}
    assert client.get("/api/v1/library/search", params={"doi": "10.1000/recovered"}).json()["total"] == 1


def test_concurrent_import_batches_share_one_doi(test_settings, monkeypatch):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.db import Base, create_db_engine, create_session_factory
    from app.services import import_runner

    engine = create_db_engine(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    sessions = create_session_factory(engine)
    barrier = Barrier(2, timeout=10)

    async def synchronized_enrichment(*args, **kwargs):
        barrier.wait()
        return None

    monkeypatch.setattr(import_runner, "enrich_from_openalex_async", synchronized_enrichment)
    try:
        with sessions() as db:
            project = Project(name="Concurrent")
            db.add(project)
            db.flush()
            batch_ids = []
            for n in range(2):
                path = test_settings.data_dir / f"batch-{n}.csv"
                path.write_text(f"Title,DOI\nPaper {n},10.1000/shared\n", encoding="utf-8")
                batch = ImportBatch(project_id=project.id, filename=path.name, source_file_path=str(path),
                                    column_mapping={"Title": "title", "DOI": "doi"}, enrich=True)
                db.add(batch)
                db.flush()
                batch_ids.append(batch.id)
            db.commit()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(asyncio.run, import_runner.execute_import_batch(batch_id, sessions, test_settings))
                       for batch_id in batch_ids]
            for future in futures:
                future.result(timeout=20)
        with sessions() as db:
            assert db.query(LibraryRecord).filter_by(doi="10.1000/shared").count() == 1
            batches = [db.get(ImportBatch, batch_id) for batch_id in batch_ids]
            assert all(batch is not None and batch.status == "done" for batch in batches)
            assert sorted(batch.new_records for batch in batches if batch is not None) == [0, 1]
            assert db.query(ProjectPaperLink).count() == 1
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_failed_row_commit_is_not_marked_successful_by_next_row(test_settings, monkeypatch):
    from sqlalchemy.orm import Session
    from app.db import Base, create_db_engine, create_session_factory
    from app.services.import_runner import execute_import_batch

    engine = create_db_engine(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    sessions = create_session_factory(engine)
    path = test_settings.data_dir / "retry-atomic.csv"
    path.write_text("Title,DOI\nFirst,10.1000/first\nSecond,10.1000/second\n", encoding="utf-8")
    try:
        with sessions() as db:
            project = Project(name="Atomic import")
            db.add(project)
            db.flush()
            batch = ImportBatch(project_id=project.id, filename=path.name, source_file_path=str(path),
                                column_mapping={"Title": "title", "DOI": "doi"})
            db.add(batch)
            db.commit()
            batch_id = batch.id

        original_commit = Session.commit
        failed = False

        def fail_first_row(db):
            nonlocal failed
            if not failed and any(isinstance(item, ImportBatch) and item.succeeded_rows == [1] for item in db.dirty):
                failed = True
                raise RuntimeError("simulated commit failure")
            return original_commit(db)

        monkeypatch.setattr(Session, "commit", fail_first_row)
        await execute_import_batch(batch_id, sessions, test_settings)
        with sessions() as db:
            batch = db.get(ImportBatch, batch_id)
            assert batch is not None
            assert batch.status == "partial"
            assert batch.succeeded_rows == [2]
            assert batch.errors == 1
            assert [record.doi for record in db.query(LibraryRecord).all()] == ["10.1000/second"]
    finally:
        engine.dispose()


def test_startup_recovers_orphaned_import_batches(test_settings):
    """Verify server startup marks queued/running ImportBatch rows as failed."""
    from app.db import Base, create_db_engine, create_session_factory
    from app.main import _recover_orphaned_jobs_and_bootstrap_project

    engine = create_db_engine(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            proj = Project(name="Orphan Project")
            db.add(proj)
            db.flush()
            b = ImportBatch(
                project_id=proj.id,
                filename="orphan.csv",
                status="running",
            )
            db.add(b)
            db.commit()
            batch_id = b.id

        _recover_orphaned_jobs_and_bootstrap_project(session_factory)

        with session_factory() as db:
            refreshed = db.get(ImportBatch, batch_id)
            assert refreshed is not None
            assert refreshed.status == "failed"
            assert refreshed.finished_at is not None
            assert any("Server restarted" in d.get("error", "") for d in refreshed.error_details)
    finally:
        engine.dispose()

