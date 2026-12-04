from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import create_db_engine, create_session_factory, normalize_database_url
from app.errors import AppError
from app.main import create_app
from app.models import LibraryPdfVersion
from app.services.file_storage import DriveStorage, drive_file_id, materialize_file, save_file


def drive_settings(tmp_path: Path) -> Settings:
    return Settings(database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        data_dir=tmp_path / "data", storage_backend="google_drive",
        google_drive_folder_id="folder-1", google_drive_client_id="client",
        google_drive_client_secret="secret", google_drive_refresh_token="refresh")


def test_neon_url_preserves_encoded_password_and_tls():
    url = normalize_database_url("postgresql://user:p%40ss@host/db?sslmode=require")
    assert url == "postgresql+psycopg://user:p%40ss@host/db?sslmode=require"
    assert drive_file_id("drive://abc_123-xyz") == "abc_123-xyz"
    assert drive_file_id("drive://../secret") is None


@respx.mock
def test_drive_upload_uses_related_multipart_and_download_is_temporary(tmp_path):
    settings = drive_settings(tmp_path)
    respx.post("https://oauth2.googleapis.com/token").mock(return_value=httpx.Response(200, json={"access_token": "access"}))
    respx.get("https://www.googleapis.com/drive/v3/files").mock(return_value=httpx.Response(200, json={"files": []}))
    upload = respx.post("https://www.googleapis.com/upload/drive/v3/files").mock(return_value=httpx.Response(200, json={"id": "pdf-1"}))
    payload = b"%PDF-1.4 test"
    reference = save_file(settings, payload, settings.data_dir / "paper.pdf", "application/pdf")
    assert reference == "drive://pdf-1"
    request = upload.calls.last.request
    assert request.headers["content-type"].startswith("multipart/related; boundary=")
    assert b'"parents": ["folder-1"]' in request.content
    assert payload in request.content
    assert request.headers["authorization"] == "Bearer access"
    respx.get("https://www.googleapis.com/drive/v3/files/pdf-1").mock(return_value=httpx.Response(200, content=payload))
    with materialize_file(reference, settings) as path:
        assert path.read_bytes() == payload
    assert not path.exists()


@respx.mock
def test_drive_error_does_not_leak_token_or_keep_partial_download(tmp_path):
    settings = drive_settings(tmp_path)
    respx.post("https://oauth2.googleapis.com/token").mock(return_value=httpx.Response(200, json={"access_token": "sensitive-access"}))
    respx.get("https://www.googleapis.com/drive/v3/files/missing").mock(return_value=httpx.Response(404))
    with pytest.raises(AppError) as error:
        with materialize_file("drive://missing", settings):
            pass
    assert error.value.status_code == 404
    assert "sensitive-access" not in str(error.value)
    assert not list(settings.data_dir.glob("drive-*"))


def test_drive_pdfs_and_retry_sources_survive_local_files_removed(tmp_path, monkeypatch):
    settings = drive_settings(tmp_path)
    stored: dict[str, bytes] = {}

    def upload(_self, content, _name, _mime):
        file_id = f"file-{len(stored) + 1}"
        stored[file_id] = content
        return f"drive://{file_id}"

    def download(_self, file_id, path, _max_bytes):
        path.write_bytes(stored[file_id])

    monkeypatch.setattr(DriveStorage, "upload", upload)
    monkeypatch.setattr(DriveStorage, "download", download)
    with TestClient(create_app(settings)) as client:
        project_id = client.get("/api/v1/projects").json()[0]["id"]
        result = client.post(f"/api/v1/projects/{project_id}/imports/pdf?add_to_project=true",
            files={"file": ("cloud.pdf", b"%PDF-1.4 persistent content", "application/pdf")})
        assert result.status_code == 200, result.text
        record = result.json()
        version = record["pdf_versions"][0]
        engine = create_db_engine(settings.database_url)
        with create_session_factory(engine)() as db:
            assert db.scalar(select(LibraryPdfVersion)).file_path.startswith("drive://")
        engine.dispose()
        for path in settings.data_dir.rglob("*"):
            if path.is_file():
                path.unlink()
        response = client.get(f"/api/v1/library/{record['id']}/pdf/{version['id']}")
        assert response.status_code == 200
        assert response.content == b"%PDF-1.4 persistent content"
        assert response.headers["content-disposition"].startswith("inline;")
        assert client.get("/api/v1/library/search?has_pdf=true").json()["total"] == 1

        imported = client.post(f"/api/v1/projects/{project_id}/imports/upload",
            files={"file": ("retry.csv", b"Title,DOI\nRetry row,invalid\n", "text/csv")},
            data={"enrich": "false"})
        assert imported.status_code == 200, imported.text
        batch_id = imported.json()["id"]
        rows = client.get(f"/api/v1/imports/{batch_id}/rows")
        assert rows.status_code == 200, rows.text
        retry = client.post(f"/api/v1/imports/{batch_id}/retry",
            json={"row_overrides": {"1": {"doi": "10.1000/retried"}}})
        assert retry.status_code == 200, retry.text
        assert retry.json()["status"] == "done"
        assert not list(settings.data_dir.glob("drive-*"))


def test_cloud_api_requires_secret_but_health_is_public(tmp_path):
    settings = Settings(database_url=f"sqlite:///{(tmp_path / 'auth.db').as_posix()}",
                        data_dir=tmp_path / "data", require_api_key=True, api_access_key="server-secret")
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/projects").status_code == 401
        assert client.get("/api/v1/projects", headers={"x-litlens-api-key": "wrong"}).status_code == 401
        assert client.get("/api/v1/projects", headers={"x-litlens-api-key": "server-secret"}).status_code == 200


def test_missing_drive_credentials_allow_metadata_but_never_fall_back_to_disk(tmp_path):
    settings = Settings(database_url=f"sqlite:///{(tmp_path / 'pending.db').as_posix()}",
                        data_dir=tmp_path / "data", storage_backend="google_drive")
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").json()["services"]["storage_configured"] is False
        project_id = client.get("/api/v1/projects").json()[0]["id"]
        response = client.post(f"/api/v1/projects/{project_id}/imports/pdf?add_to_project=true",
            files={"file": ("pending.pdf", b"%PDF-1.4 pending configuration", "application/pdf")})
        assert response.status_code == 503, response.text
        assert response.json()["code"] == "DRIVE_NOT_CONFIGURED"
        assert client.get("/api/v1/library/search").json()["total"] == 0
        assert not list(settings.data_dir.rglob("*.pdf"))
