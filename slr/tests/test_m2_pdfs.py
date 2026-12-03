from __future__ import annotations

import socket
import time
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_db_engine, create_session_factory
from app.main import create_app
from app.models import Paper


def _public_dns(_host: str, _port: object) -> list:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


def _poll_pdf_job(client: TestClient, project_id: int, job_id: int) -> dict:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/projects/{project_id}/pdfs/jobs/{job_id}")
        assert r.status_code == 200
        if r.json()["status"] in ("done", "failed"):
            return r.json()
        time.sleep(0.05)
    raise AssertionError("PDF job did not finish")


def _seed_papers(settings: Settings, project_id: int) -> dict[str, int]:
    engine = create_db_engine(settings.database_url)
    SessionLocal = create_session_factory(engine)
    with SessionLocal() as db:
        p_inc_oa = Paper(
            project_id=project_id,
            doi="10.1000/oa1",
            title="Included OA Paper",
            title_norm="included oa paper",
            screening_status="include",
            is_open_access=True,
            oa_url="https://oa.example.org/paper1.pdf",
        )
        p_inc_upw = Paper(
            project_id=project_id,
            doi="10.1000/upw1",
            title="Included Unpaywall Paper",
            title_norm="included unpaywall paper",
            screening_status="include",
            is_open_access=False,
            oa_url=None,
        )
        p_inc_paywall = Paper(
            project_id=project_id,
            doi="10.1000/pay1",
            title="Included Paywall HTML",
            title_norm="included paywall html",
            screening_status="include",
            is_open_access=True,
            oa_url="https://paywall.example.org/login",
        )
        p_pending = Paper(
            project_id=project_id,
            doi="10.1000/pend1",
            title="Pending Paper",
            title_norm="pending paper",
            screening_status="pending",
            is_open_access=True,
            oa_url="https://oa.example.org/pending.pdf",
        )
        p_excluded = Paper(
            project_id=project_id,
            doi="10.1000/exc1",
            title="Excluded Paper",
            title_norm="excluded paper",
            screening_status="exclude",
            is_open_access=True,
            oa_url="https://oa.example.org/exc.pdf",
        )
        db.add_all([p_inc_oa, p_inc_upw, p_inc_paywall, p_pending, p_excluded])
        db.commit()
        ids = {
            "oa": p_inc_oa.id,
            "upw": p_inc_upw.id,
            "paywall": p_inc_paywall.id,
            "pending": p_pending.id,
            "excluded": p_excluded.id,
        }
    engine.dispose()
    return ids


def test_module2_list_excludes_pending_and_excluded_and_downloads_with_unpaywall_and_html_guard(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    app.state.pdf_dns_resolver = _public_dns

    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        ids = _seed_papers(test_settings, pid)

        # Screening list for Module 2 only includes screening_status=include
        m2_list = client.get(
            f"/api/v1/projects/{pid}/papers", params={"screening_status": "include"}
        ).json()
        assert m2_list["total"] == 3

        with respx.mock:
            respx.get("https://oa.example.org/paper1.pdf").mock(
                return_value=httpx.Response(
                    200,
                    content=b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n",
                    headers={"Content-Type": "application/pdf"},
                )
            )
            respx.get("https://api.unpaywall.org/v2/10.1000/upw1").mock(
                return_value=httpx.Response(
                    200,
                    json={"best_oa_location": {"url_for_pdf": "https://repo.example.org/upw1.pdf"}},
                )
            )
            respx.get("https://repo.example.org/upw1.pdf").mock(
                return_value=httpx.Response(
                    200,
                    content=b"%PDF-1.5\n%valid\n",
                    headers={"Content-Type": "application/pdf"},
                )
            )
            respx.get("https://paywall.example.org/login").mock(
                return_value=httpx.Response(
                    200,
                    text="<html><body>Login required</body></html>",
                    headers={"Content-Type": "text/html"},
                )
            )
            respx.get("https://api.unpaywall.org/v2/10.1000/pay1").mock(
                return_value=httpx.Response(404)
            )

            job_resp = client.post(f"/api/v1/projects/{pid}/pdfs/download")
            assert job_resp.status_code == 202
            done = _poll_pdf_job(client, pid, job_resp.json()["id"])
            assert done["progress_json"]["oa_downloaded"] == 2
            assert done["progress_json"]["manual_needed"] == 1

        oa_paper = client.get(f"/api/v1/projects/{pid}/papers/{ids['oa']}").json()
        assert oa_paper["status"] == "oa_downloaded"
        assert Path(oa_paper["pdf_path"]).is_file()

        pay_paper = client.get(f"/api/v1/projects/{pid}/papers/{ids['paywall']}").json()
        assert pay_paper["status"] == "manual_needed"
        assert pay_paper["pdf_path"] is None
        assert "HTML" in (pay_paper["pdf_error"] or "")

        # Pending & excluded untouched
        pend = client.get(f"/api/v1/projects/{pid}/papers/{ids['pending']}").json()
        assert pend["status"] == "metadata_only"
        assert pend["pdf_path"] is None


def test_download_blocks_ssrf_private_ip(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        engine = create_db_engine(test_settings.database_url)
        SessionLocal = create_session_factory(engine)
        with SessionLocal() as db:
            p1 = Paper(
                project_id=pid,
                doi="10.1000/ssrf1",
                title="Direct Loopback SSRF",
                title_norm="direct loopback ssrf",
                screening_status="include",
                oa_url="http://127.0.0.1:8080/secret.pdf",
            )
            p2 = Paper(
                project_id=pid,
                doi="10.1000/ssrf2",
                title="Redirect Metadata SSRF",
                title_norm="redirect metadata ssrf",
                screening_status="include",
                oa_url="https://oa.example.org/redirect-trap",
            )
            db.add_all([p1, p2])
            db.commit()
            p1_id, p2_id = p1.id, p2.id
        engine.dispose()

        app.state.pdf_dns_resolver = _public_dns
        with respx.mock:
            respx.get("https://oa.example.org/redirect-trap").mock(
                return_value=httpx.Response(
                    302, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
                )
            )
            respx.get("https://api.unpaywall.org/v2/10.1000/ssrf1").mock(
                return_value=httpx.Response(404)
            )
            respx.get("https://api.unpaywall.org/v2/10.1000/ssrf2").mock(
                return_value=httpx.Response(404)
            )
            job_resp = client.post(f"/api/v1/projects/{pid}/pdfs/download")
            _poll_pdf_job(client, pid, job_resp.json()["id"])

        for paper_id in (p1_id, p2_id):
            detail = client.get(f"/api/v1/projects/{pid}/papers/{paper_id}").json()
            assert detail["status"] == "manual_needed"
            assert detail["pdf_path"] is None
            assert "SSRF" in (detail["pdf_error"] or "")


def test_manual_upload_validates_pdf_magic_bytes_and_persists_to_project_dir(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        ids = _seed_papers(test_settings, pid)

        # Fake .pdf containing plain text -> 422 INVALID_PDF_FILE
        bad_resp = client.post(
            f"/api/v1/projects/{pid}/papers/{ids['paywall']}/pdf",
            files={"file": ("fake.pdf", b"Not a real PDF content", "application/pdf")},
        )
        assert bad_resp.status_code == 422
        assert bad_resp.json()["code"] == "INVALID_PDF_FILE"

        # Valid %PDF- upload -> persists to /projects/{pid}/pdfs/{paper_id}.pdf
        ok_resp = client.post(
            f"/api/v1/projects/{pid}/papers/{ids['paywall']}/pdf",
            files={"file": ("paper.pdf", b"%PDF-1.4\n%hello world\n", "application/pdf")},
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["status"] == "manual_uploaded"
        saved_path = Path(body["pdf_path"])
        assert saved_path.is_file()
        assert saved_path.parent == (test_settings.data_dir / "projects" / str(pid) / "pdfs").resolve()

        # Serving PDF endpoint works
        dl_resp = client.get(f"/api/v1/projects/{pid}/papers/{ids['paywall']}/pdf")
        assert dl_resp.status_code == 200
        assert dl_resp.content.startswith(b"%PDF-1.4")
        assert dl_resp.headers["content-disposition"].startswith("inline;")
