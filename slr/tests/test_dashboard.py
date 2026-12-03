from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_db_engine, create_session_factory
from app.models import (
    ImportBatch,
    LibraryPdfVersion,
    LibraryRecord,
    ModuleJob,
    Paper,
    ProjectPaperLink,
    SearchRun,
)
from app.services.migration_script import migrate_to_library


def _make_session(test_settings: Settings):
    engine = create_db_engine(test_settings.database_url)
    return engine, create_session_factory(engine)


def test_dashboard_empty_project_and_404(client: TestClient) -> None:
    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Empty Dashboard Project",
            "research_question": "What is the effect?",
            "inclusion_criteria": "RCT only",
            "exclusion_criteria": "Animal studies",
        },
    )
    assert create_resp.status_code == 201
    proj = create_resp.json()

    resp = client.get(f"/api/v1/projects/{proj['id']}/dashboard")
    assert resp.status_code == 200
    data = resp.json()
    assert data["project_id"] == proj["id"]
    assert data["project_name"] == "Empty Dashboard Project"
    assert data["research_question"] == "What is the effect?"
    assert data["inclusion_criteria"] == "RCT only"
    assert data["exclusion_criteria"] == "Animal studies"
    assert data["extraction_schema_hash"] == proj["extraction_schema_hash"]
    assert data["total_papers"] == 0
    assert data["pending_screening_count"] == 0
    assert data["included_count"] == 0
    assert data["excluded_count"] == 0
    assert data["screened_count"] == 0
    assert data["pdf_count"] == 0
    assert data["missing_pdf_count"] == 0
    assert data["extracted_count"] == 0
    assert data["stale_schema_count"] == 0
    assert data["duplicate_suspects_count"] == 0
    assert data["library_sourced_count"] == 0
    assert data["last_activity_at"] is not None

    missing_resp = client.get("/api/v1/projects/999999/dashboard")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "PROJECT_NOT_FOUND"


def test_dashboard_counts_screening_pdfs_extraction_stale_and_library_origin(
    client: TestClient, test_settings: Settings
) -> None:
    proj = client.post("/api/v1/projects", json={"name": "Metrics Project"}).json()
    pid = proj["id"]
    current_hash = proj["extraction_schema_hash"]

    (test_settings.data_dir / "dummy1.pdf").write_bytes(b"%PDF-1.4\nlegacy")
    library_pdf = test_settings.data_dir / "library" / "pdfs" / "lib2_v1.pdf"
    library_pdf.parent.mkdir(parents=True, exist_ok=True)
    library_pdf.write_bytes(b"%PDF-1.4\nlibrary")

    engine, SessionLocal = _make_session(test_settings)
    try:
        with SessionLocal() as db:
            # 1. Pending paper (legacy Paper row)
            p_pending = Paper(
                project_id=pid,
                doi="10.1000/p-pending",
                title="Pending Paper",
                title_norm="pending paper",
                screening_status="pending",
            )
            # 2. Included paper with PDF and fresh extraction (legacy Paper row)
            p_inc_fresh = Paper(
                project_id=pid,
                doi="10.1000/p-inc-fresh",
                title="Included Fresh",
                title_norm="included fresh",
                screening_status="include",
                status="extracted",
                pdf_path=str(test_settings.data_dir / "dummy1.pdf"),
                extracted_json={"doi": "10.1000/p-inc-fresh"},
                extraction_schema_hash=current_hash,
            )
            # 3. Excluded paper (legacy "excluded" spelling) with PDF (should NOT count in pdf_count)
            p_excl = Paper(
                project_id=pid,
                doi="10.1000/p-excl",
                title="Excluded Legacy",
                title_norm="excluded legacy",
                screening_status="excluded",
                pdf_path=str(test_settings.data_dir / "dummy_excl.pdf"),
            )
            # 4. Soft-deleted paper (must be ignored)
            p_deleted = Paper(
                project_id=pid,
                doi="10.1000/p-del",
                title="Deleted Paper",
                title_norm="deleted paper",
                screening_status="include",
                deleted_at=datetime.now(UTC),
            )
            db.add_all([p_pending, p_inc_fresh, p_excl, p_deleted])

            # Library records & ProjectPaperLinks
            r_lib_inc_missing_pdf = LibraryRecord(
                doi="10.1000/lib-1",
                title="Library Included Missing PDF Stale",
                title_norm="library included missing pdf stale",
            )
            r_lib_inc_with_pdf = LibraryRecord(
                doi="10.1000/lib-2",
                title="Library Included With PDF No Hash",
                title_norm="library included with pdf no hash",
            )
            r_import_pending = LibraryRecord(
                doi="10.1000/imp-1",
                title="Imported Pending",
                title_norm="imported pending",
            )
            r_lib_deleted = LibraryRecord(
                doi="10.1000/lib-del",
                title="Library Deleted",
                title_norm="library deleted",
            )
            db.add_all(
                [r_lib_inc_missing_pdf, r_lib_inc_with_pdf, r_import_pending, r_lib_deleted]
            )
            db.flush()

            pdf_ver = LibraryPdfVersion(
                library_record_id=r_lib_inc_with_pdf.id,
                version=1,
                file_path=str(test_settings.data_dir / "library" / "pdfs" / "lib2_v1.pdf"),
                file_hash="abc123",
                file_size_bytes=128,
            )
            db.add(pdf_ver)
            db.flush()

            db.add_all(
                [
                    ProjectPaperLink(
                        project_id=pid,
                        library_record_id=r_lib_inc_missing_pdf.id,
                        screening_status="included",  # legacy spelling on link
                        extracted_json={"doi": "10.1000/lib-1"},
                        extraction_schema_hash="old-hash",
                        source_origin="library",
                    ),
                    ProjectPaperLink(
                        project_id=pid,
                        library_record_id=r_lib_inc_with_pdf.id,
                        screening_status="include",
                        pdf_version_id=pdf_ver.id,
                        extracted_json={"doi": "10.1000/lib-2"},
                        extraction_schema_hash=None,  # missing hash -> stale
                        source_origin="library",
                    ),
                    ProjectPaperLink(
                        project_id=pid,
                        library_record_id=r_import_pending.id,
                        screening_status="pending",
                        source_origin="import",
                    ),
                    ProjectPaperLink(
                        project_id=pid,
                        library_record_id=r_lib_deleted.id,
                        screening_status="include",
                        source_origin="library",
                        deleted_at=datetime.now(UTC),
                    ),
                ]
            )
            db.commit()
    finally:
        engine.dispose()

    dash = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert dash["total_papers"] == 6
    assert dash["pending_screening_count"] == 2
    assert dash["included_count"] == 3
    assert dash["excluded_count"] == 1
    assert dash["screened_count"] == 4
    assert dash["pdf_count"] == 2
    assert dash["missing_pdf_count"] == 1
    assert dash["extracted_count"] == 3
    assert dash["stale_schema_count"] == 2
    assert dash["library_sourced_count"] == 2

    # ProjectSummary in list & detail must match
    proj_list = client.get("/api/v1/projects").json()
    matched = next(item for item in proj_list if item["id"] == pid)
    assert matched["paper_count"] == 6
    assert matched["pending_screening_count"] == 2
    assert matched["included_count"] == 3
    assert matched["pdf_count"] == 2
    assert matched["extracted_count"] == 3
    assert matched["last_activity_at"] == dash["last_activity_at"]

    # Changing schema makes the previously fresh paper stale as well (2 -> 3)
    new_schema = list(proj["extraction_schema"]) + [
        {"key": "notes", "label": "Notes", "type": "string", "required": False, "description": ""}
    ]
    patch_resp = client.patch(f"/api/v1/projects/{pid}", json={"extraction_schema": new_schema})
    assert patch_resp.status_code == 200
    dash_after_schema = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert dash_after_schema["stale_schema_count"] == 3


def test_dashboard_does_not_double_count_migrated_papers(
    client: TestClient, test_settings: Settings
) -> None:
    proj = client.post("/api/v1/projects", json={"name": "Migrated Project"}).json()
    pid = proj["id"]

    pdf_file = test_settings.data_dir / "projects" / str(pid) / "pdfs" / "1.pdf"
    pdf_file.parent.mkdir(parents=True, exist_ok=True)
    pdf_file.write_bytes(b"%PDF-1.4\n%migrated\n")

    engine, SessionLocal = _make_session(test_settings)
    try:
        with SessionLocal() as db:
            db.add_all(
                [
                    Paper(
                        project_id=pid,
                        doi="10.1000/mig-1",
                        title="Migrated One",
                        title_norm="migrated one",
                        screening_status="include",
                        pdf_path=str(pdf_file),
                    ),
                    Paper(
                        project_id=pid,
                        doi=None,
                        title="Migrated No DOI",
                        title_norm="migrated no doi",
                        screening_status="pending",
                    ),
                ]
            )
            db.commit()
            migrate_to_library(db, dry_run=False, data_dir=test_settings.data_dir)
    finally:
        engine.dispose()

    dash = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert dash["total_papers"] == 2
    assert dash["included_count"] == 1
    assert dash["pending_screening_count"] == 1
    assert dash["pdf_count"] == 1
    assert dash["missing_pdf_count"] == 0


def test_dashboard_duplicate_suspects_decrement_on_dismiss_and_merge(
    client: TestClient, test_settings: Settings
) -> None:
    proj = client.post("/api/v1/projects", json={"name": "Dup Project"}).json()
    pid = proj["id"]

    engine, SessionLocal = _make_session(test_settings)
    try:
        with SessionLocal() as db:
            # Pair 1: Library records with near-identical titles (no DOI)
            r1 = LibraryRecord(
                doi=None,
                title="Deep Learning for ICU Sepsis Prediction",
                title_norm="deep learning for icu sepsis prediction",
                year=2024,
            )
            r2 = LibraryRecord(
                doi=None,
                title="Deep Learning for ICU Sepsis Prediction Study",
                title_norm="deep learning for icu sepsis prediction study",
                year=2024,
            )
            # Pair 2: Another pair of similar records
            r3 = LibraryRecord(
                doi="10.1000/d3",
                title="Transformer Models in Clinical NLP",
                title_norm="transformer models in clinical nlp",
                year=2023,
            )
            r4 = LibraryRecord(
                doi=None,
                title="Transformer Models in Clinical NLP Review",
                title_norm="transformer models in clinical nlp review",
                year=2023,
            )
            # Legacy Paper possible_duplicate_of pair (unrelated to library records)
            p1 = Paper(
                project_id=pid,
                doi="10.1000/leg-1",
                title="Alpha Trial",
                title_norm="alpha trial",
                screening_status="pending",
            )
            db.add_all([r1, r2, r3, r4, p1])
            db.flush()
            p2 = Paper(
                project_id=pid,
                doi=None,
                title="Alpha Trial Followup",
                title_norm="alpha trial followup",
                screening_status="pending",
                possible_duplicate_of=p1.id,
                duplicate_similarity=0.88,
            )
            db.add(p2)
            db.add_all(
                [
                    ProjectPaperLink(project_id=pid, library_record_id=r1.id),
                    ProjectPaperLink(project_id=pid, library_record_id=r2.id),
                    ProjectPaperLink(project_id=pid, library_record_id=r3.id),
                    ProjectPaperLink(project_id=pid, library_record_id=r4.id),
                ]
            )
            db.commit()
            r1_id, r2_id, r3_id, r4_id = r1.id, r2.id, r3.id, r4.id
            legacy_paper_id = p2.id
    finally:
        engine.dispose()

    # Check library pending duplicates endpoint matches 2 library pairs
    pending_lib = client.get(f"/api/v1/library/duplicates/pending?project_id={pid}").json()
    assert pending_lib["total"] == 2

    # Dashboard includes 2 library pairs + 1 Paper.possible_duplicate_of pair = 3
    dash1 = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert dash1["duplicate_suspects_count"] == 3
    assert dash1["library_duplicate_suspects_count"] == pending_lib["total"]
    legacy = client.get(f"/api/v1/projects/{pid}/papers", params={"work_filter": "legacy_duplicates"}).json()
    assert legacy["total"] == dash1["duplicate_suspects_count"] - dash1["library_duplicate_suspects_count"] == 1

    # Dismiss Pair 1 -> decrements to 2
    dismiss_resp = client.post(
        "/api/v1/library/duplicates/dismiss",
        json={"record_a_id": r1_id, "record_b_id": r2_id},
    )
    assert dismiss_resp.status_code == 200
    dash2 = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert dash2["duplicate_suspects_count"] == 2

    # Merge Pair 2 -> decrements to 1
    merge_resp = client.post(
        "/api/v1/library/merge",
        json={"target_id": r3_id, "source_id": r4_id},
    )
    assert merge_resp.status_code == 200
    dash3 = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert dash3["duplicate_suspects_count"] == 1

    prepared = client.post(f"/api/v1/projects/{pid}/papers/{legacy_paper_id}/prepare-duplicate")
    assert prepared.status_code == 200
    dash4 = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    pending = client.get(f"/api/v1/library/duplicates/pending?project_id={pid}").json()
    assert dash4["duplicate_suspects_count"] == dash4["library_duplicate_suspects_count"] == pending["total"] == 1
    assert client.get(f"/api/v1/projects/{pid}/papers", params={"work_filter": "legacy_duplicates"}).json()["total"] == 0


def test_marked_legacy_pair_is_listed_and_can_be_dismissed(client, test_settings):
    from app.services.papers_compat import register_search_paper

    pid = client.post("/api/v1/projects", json={"name": "Marked pair"}).json()["id"]
    engine, session_factory = _make_session(test_settings)
    try:
        with session_factory() as db:
            first = Paper(project_id=pid, title="Alpha", title_norm="alpha")
            db.add(first)
            db.flush()
            second = Paper(project_id=pid, title="Entirely different", title_norm="entirely different",
                           possible_duplicate_of=first.id, duplicate_similarity=0.88)
            db.add(second)
            db.flush()
            register_search_paper(db, first)
            register_search_paper(db, second)
            db.commit()
    finally:
        engine.dispose()

    dashboard = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    pending = client.get("/api/v1/library/duplicates/pending", params={"project_id": pid}).json()
    assert dashboard["duplicate_suspects_count"] == dashboard["library_duplicate_suspects_count"] == pending["total"] == 1
    pair = pending["pairs"][0]
    assert client.post("/api/v1/library/duplicates/dismiss", json={"record_a_id": pair["record_a"]["id"], "record_b_id": pair["record_b"]["id"]}).status_code == 200
    assert client.get(f"/api/v1/projects/{pid}/dashboard").json()["duplicate_suspects_count"] == 0
    assert client.get("/api/v1/library/duplicates/pending", params={"project_id": pid}).json()["total"] == 0


def test_duplicate_candidates_include_common_exact_titles_in_large_projects():
    from app.services.dashboard import _LibRecLite, _candidate_pairs_from_library_records

    records = [_LibRecLite(id=i, doi=None, title_norm=f"icu trial {i}", year=None) for i in range(301)]
    records[0].title_norm = "icu trial"
    records[1].title_norm = "icu trial"
    assert (0, 1) in _candidate_pairs_from_library_records(records)


def test_dashboard_last_activity_and_readonly_immutability(
    client: TestClient, test_settings: Settings
) -> None:
    proj = client.post("/api/v1/projects", json={"name": "Activity Project"}).json()
    pid = proj["id"]

    future_run_ts = datetime.now(UTC) + timedelta(minutes=10)
    future_import_ts = datetime.now(UTC) + timedelta(minutes=25)
    future_job_ts = datetime.now(UTC) + timedelta(minutes=15)

    engine, SessionLocal = _make_session(test_settings)
    try:
        with SessionLocal() as db:
            db.add(
                SearchRun(
                    project_id=pid,
                    keyword="icu",
                    boolean_query="icu",
                    run_fingerprint="fp-1",
                    sources=["openalex"],
                    status="done",
                    finished_at=future_run_ts,
                )
            )
            db.add(
                ModuleJob(
                    project_id=pid,
                    job_type="pdf_download",
                    status="done",
                    finished_at=future_job_ts,
                )
            )
            db.add(
                ImportBatch(
                    project_id=pid,
                    filename="refs.csv",
                    status="done",
                    finished_at=future_import_ts,
                )
            )
            db.commit()
    finally:
        engine.dispose()

    dash1 = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    parsed = datetime.fromisoformat(dash1["last_activity_at"])
    assert abs((parsed - future_import_ts).total_seconds()) < 1.0

    # Read-only endpoints must not mutate last_activity_at
    list_item = next(p for p in client.get("/api/v1/projects").json() if p["id"] == pid)
    detail_item = client.get(f"/api/v1/projects/{pid}").json()
    dash2 = client.get(f"/api/v1/projects/{pid}/dashboard").json()
    assert list_item["last_activity_at"] == dash1["last_activity_at"]
    assert detail_item["last_activity_at"] == dash1["last_activity_at"]
    assert dash2["last_activity_at"] == dash1["last_activity_at"]


def test_dashboard_performance_2000_records_under_200ms(
    client: TestClient, test_settings: Settings
) -> None:
    proj_papers = client.post("/api/v1/projects", json={"name": "Perf Papers 2000"}).json()
    proj_links = client.post("/api/v1/projects", json={"name": "Perf Links 2000"}).json()
    pid_papers = proj_papers["id"]
    pid_links = proj_links["id"]
    schema_hash = proj_papers["extraction_schema_hash"]

    engine, SessionLocal = _make_session(test_settings)
    try:
        with SessionLocal() as db:
            papers_bulk = [
                Paper(
                    project_id=pid_papers,
                    doi=f"10.1000/perf-p-{i}",
                    title=f"Randomized Clinical Study {i} Topic {i % 100} Method {i * 7}",
                    title_norm=f"randomized clinical study {i} topic {i % 100} method {i * 7}",
                    screening_status="include" if i % 3 == 0 else ("exclude" if i % 3 == 1 else "pending"),
                    pdf_path=f"/tmp/p{i}.pdf" if i % 6 == 0 else None,
                    status="extracted" if i % 12 == 0 else "metadata_only",
                    extracted_json={"doi": f"10.1000/perf-p-{i}"} if i % 12 == 0 else None,
                    extraction_schema_hash=schema_hash if i % 24 == 0 else "old",
                )
                for i in range(2000)
            ]
            db.add_all(papers_bulk)

            records_bulk = [
                LibraryRecord(
                    doi=f"10.2000/perf-l-{i}",
                    title=f"Cohort Investigation {i} Biomarker {i * 13} Outcome {i * 17}",
                    title_norm=f"cohort investigation {i} biomarker {i * 13} outcome {i * 17}",
                    year=2000 + (i % 25),
                )
                for i in range(2000)
            ]
            db.add_all(records_bulk)
            db.flush()

            links_bulk = [
                ProjectPaperLink(
                    project_id=pid_links,
                    library_record_id=rec.id,
                    screening_status="include" if i % 2 == 0 else "pending",
                    source_origin="library" if i % 4 == 0 else "search",
                )
                for i, rec in enumerate(records_bulk)
            ]
            db.add_all(links_bulk)
            db.add_all([
                Paper(project_id=pid_links, doi=record.doi, title=record.title,
                      title_norm=record.title_norm, screening_status=links_bulk[i].screening_status)
                for i, record in enumerate(records_bulk)
            ])
            db.commit()
    finally:
        engine.dispose()

    # Collect cycles from constructing thousands of ORM fixtures before timing
    # requests. Otherwise GC for test setup can run inside an unrelated request.
    import gc
    gc.collect()

    # Measure both 2000-record projects with the same strict 200 ms budget.
    t0 = time.perf_counter()
    r1 = client.get(f"/api/v1/projects/{pid_papers}/dashboard")
    elapsed_papers_ms = (time.perf_counter() - t0) * 1000.0
    assert r1.status_code == 200
    assert r1.json()["total_papers"] == 2000
    assert elapsed_papers_ms < 200.0, f"Paper dashboard took {elapsed_papers_ms:.1f}ms"

    t1 = time.perf_counter()
    r2 = client.get(f"/api/v1/projects/{pid_links}/dashboard")
    elapsed_links_ms = (time.perf_counter() - t1) * 1000.0
    assert r2.status_code == 200
    assert r2.json()["total_papers"] == 2000
    assert r2.json()["library_sourced_count"] == 500
    assert elapsed_links_ms < 200.0, f"Links dashboard took {elapsed_links_ms:.1f}ms"
