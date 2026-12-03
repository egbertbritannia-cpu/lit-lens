"""Durable local/Drive file storage. Database paths use opaque drive:// IDs."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from fastapi.responses import FileResponse

import httpx

from app.config import Settings
from app.errors import AppError

_DRIVE_PATH = re.compile(r"^drive://([A-Za-z0-9_-]+)$")


def drive_file_id(path: str) -> str | None:
    match = _DRIVE_PATH.fullmatch(path)
    return match.group(1) if match else None


def _local_path(path: str, settings: Settings) -> Path:
    candidate = Path(path).resolve()
    if not candidate.is_relative_to(settings.data_dir.resolve()):
        raise AppError(404, "FILE_NOT_FOUND", "Đường dẫn file không hợp lệ.")
    return candidate


class DriveStorage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _token(self, client: httpx.Client) -> str:
        settings = self.settings
        if not all((settings.google_drive_client_id, settings.google_drive_client_secret,
                    settings.google_drive_refresh_token, settings.google_drive_folder_id)):
            raise AppError(503, "DRIVE_NOT_CONFIGURED", "Chưa cấu hình kết nối Google Drive.")
        response = client.post("https://oauth2.googleapis.com/token", data={
            "client_id": settings.google_drive_client_id,
            "client_secret": settings.google_drive_client_secret,
            "refresh_token": settings.google_drive_refresh_token,
            "grant_type": "refresh_token",
        })
        if not response.is_success or not response.json().get("access_token"):
            raise AppError(503, "DRIVE_AUTH_FAILED", "Kết nối Drive hết hiệu lực. Hãy kết nối lại.")
        return str(response.json()["access_token"])

    def upload(self, content: bytes, name: str, mime_type: str) -> str:
        digest = hashlib.sha256(content).hexdigest()
        with httpx.Client(timeout=120, follow_redirects=False) as client:
            headers = {"Authorization": f"Bearer {self._token(client)}"}
            # Search only the configured folder; never accept arbitrary URLs as storage paths.
            folder = self.settings.google_drive_folder_id or ""
            if not re.fullmatch(r"[A-Za-z0-9_-]+", folder):
                raise AppError(503, "DRIVE_NOT_CONFIGURED", "Folder ID của Drive không hợp lệ.")
            existing = client.get("https://www.googleapis.com/drive/v3/files", headers=headers, params={
                "q": f"'{folder}' in parents and trashed = false and appProperties has {{ key='sha256' and value='{digest}' }}",
                "fields": "files(id)", "pageSize": 1,
            })
            self._check(existing)
            found = existing.json().get("files", [])
            if found:
                return f"drive://{found[0]['id']}"
            metadata = {"name": name, "parents": [folder], "appProperties": {"sha256": digest}}
            boundary = uuid.uuid4().hex
            body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                    f"{json.dumps(metadata)}\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n").encode()
            body += content + f"\r\n--{boundary}--\r\n".encode()
            response = client.post("https://www.googleapis.com/upload/drive/v3/files",
                params={"uploadType": "multipart", "fields": "id"},
                headers={**headers, "Content-Type": f"multipart/related; boundary={boundary}"}, content=body)
            self._check(response)
            file_id = str(response.json()["id"])
            if not drive_file_id(f"drive://{file_id}"):
                raise AppError(502, "DRIVE_INVALID_RESPONSE", "Drive trả về ID file không hợp lệ.")
            return f"drive://{file_id}"

    @staticmethod
    def _check(response: httpx.Response) -> None:
        if response.status_code == 404:
            raise AppError(404, "FILE_NOT_FOUND", "Không tìm thấy file trên Drive hoặc đã mất quyền truy cập.")
        if not response.is_success:
            raise AppError(503, "DRIVE_UNAVAILABLE", "Không thể truy cập Drive. Vui lòng thử lại sau.")

    def download(self, file_id: str, destination: Path, max_bytes: int) -> None:
        with httpx.Client(timeout=120, follow_redirects=False) as client:
            headers = {"Authorization": f"Bearer {self._token(client)}"}
            with client.stream("GET", f"https://www.googleapis.com/drive/v3/files/{file_id}",
                               params={"alt": "media"}, headers=headers) as response:
                self._check(response)
                size = 0
                with destination.open("wb") as output:
                    for chunk in response.iter_bytes(256 * 1024):
                        size += len(chunk)
                        if size > max_bytes:
                            raise AppError(413, "FILE_TOO_LARGE", "File vượt giới hạn tải xuống.")
                        output.write(chunk)


def save_file(settings: Settings, content: bytes, destination: Path, mime_type: str) -> str:
    if len(content) > settings.max_pdf_size_mb * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", "File vượt giới hạn lưu trữ đã cấu hình.")
    if settings.storage_backend == "google_drive":
        return DriveStorage(settings).upload(content, destination.name, mime_type)
    path = _local_path(str(destination), settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as handle:
        temporary = Path(handle.name)
        handle.write(content)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return str(path)


@contextmanager
def materialize_file(path: str, settings: Settings, *, suffix: str = ".pdf") -> Iterator[Path]:
    """Download only for the lifetime of a reader/parser; no unbounded disk cache."""
    file_id = drive_file_id(path)
    if file_id:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="drive-", dir=settings.data_dir) as temporary:
            destination = Path(temporary) / f"content{suffix}"
            DriveStorage(settings).download(file_id, destination, settings.max_pdf_size_mb * 1024 * 1024)
            yield destination
    else:
        candidate = _local_path(path, settings)
        if not candidate.is_file():
            raise AppError(404, "FILE_NOT_FOUND", "Không tìm thấy file trên đĩa.")
        yield candidate


def pdf_response(path: str, settings: Settings, filename: str) -> FileResponse:
    from starlette.background import BackgroundTask
    context = materialize_file(path, settings)
    local = context.__enter__()
    return FileResponse(local, media_type="application/pdf", filename=filename,
                        content_disposition_type="inline",
                        background=BackgroundTask(context.__exit__, None, None, None))
