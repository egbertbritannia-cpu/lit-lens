from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.services.papers_compat import sync_pdf_to_library
from app.errors import AppError
from app.models import ModuleJob, Paper, utcnow

ResolverFn = Callable[..., list[Any]]
_BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal"}


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def is_safe_public_url(
    url: str,
    resolver: ResolverFn = socket.getaddrinfo,
) -> tuple[bool, str | None]:
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "URL không hợp lệ."
    if parsed.scheme not in ("http", "https"):
        return False, "Chỉ cho phép giao thức HTTP/HTTPS."
    hostname = parsed.hostname
    if not hostname:
        return False, "URL thiếu tên miền."
    lowered = hostname.lower().rstrip(".")
    if lowered in _BLOCKED_HOSTNAMES:
        return False, f"Tên miền nội bộ bị chặn (SSRF guard): {hostname}"

    try:
        ipaddress.ip_address(lowered)
        if not _is_public_ip(lowered):
            return False, f"Địa chỉ IP nội bộ/riêng tư bị chặn (SSRF guard): {hostname}"
        return True, None
    except ValueError:
        pass

    try:
        infos = resolver(lowered, None)
    except OSError as exc:
        return False, f"Không phân giải được DNS cho {hostname}: {exc}"

    if not infos:
        return False, f"Không tìm thấy bản ghi DNS cho {hostname}"

    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip_candidate = str(sockaddr[0]).split("%")[0]
        if not _is_public_ip(ip_candidate):
            return False, f"URL trỏ tới IP nội bộ bị chặn (SSRF guard): {ip_candidate}"
    return True, None


def get_project_pdf_path(settings: Settings, project_id: int, paper_id: int) -> Path:
    data_root = settings.data_dir.resolve()
    pdf_dir = (data_root / "projects" / str(project_id) / "pdfs").resolve()
    if not pdf_dir.is_relative_to(data_root):
        raise AppError(400, "INVALID_PATH", "Đường dẫn lưu PDF không hợp lệ.")
    pdf_dir.mkdir(parents=True, exist_ok=True)
    target = (pdf_dir / f"{paper_id}.pdf").resolve()
    if not target.is_relative_to(pdf_dir):
        raise AppError(400, "INVALID_PATH", "Tên file PDF không hợp lệ.")
    return target


def save_manual_pdf_upload(
    paper: Paper,
    data: bytes,
    settings: Settings,
) -> Path:
    max_bytes = settings.max_pdf_size_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise AppError(
            422,
            "PDF_TOO_LARGE",
            f"File PDF vượt quá giới hạn {settings.max_pdf_size_mb} MB.",
        )
    if not data.startswith(b"%PDF-"):
        raise AppError(
            422,
            "INVALID_PDF_FILE",
            "File tải lên không phải PDF hợp lệ (thiếu magic bytes %PDF-).",
        )
    dest = get_project_pdf_path(settings, paper.project_id, paper.id)
    tmp_path = dest.with_suffix(".pdf.tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, dest)
    return dest


async def resolve_unpaywall_pdf_url(
    doi: str,
    email: str,
    client: httpx.AsyncClient,
) -> str | None:
    url = f"https://api.unpaywall.org/v2/{doi}"
    try:
        resp = await client.get(url, params={"email": email})
    except httpx.HTTPError:
        return None
    if resp.status_code >= 400:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    best = data.get("best_oa_location")
    if isinstance(best, dict) and best.get("url_for_pdf"):
        return str(best["url_for_pdf"])
    for loc in data.get("oa_locations") or []:
        if isinstance(loc, dict) and loc.get("url_for_pdf"):
            return str(loc["url_for_pdf"])
    return None


async def _fetch_pdf_with_redirect_ssrf_guard(
    url: str,
    client: httpx.AsyncClient,
    max_bytes: int,
    resolver: ResolverFn,
    max_redirects: int = 5,
) -> tuple[bytes | None, str | None]:
    current_url = url
    for _ in range(max_redirects + 1):
        safe, reason = is_safe_public_url(current_url, resolver=resolver)
        if not safe:
            return None, reason or "SSRF blocked"

        try:
            resp = await client.get(current_url, follow_redirects=False)
        except httpx.HTTPError as exc:
            return None, f"Lỗi tải HTTP: {exc}"

        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            if not location:
                return None, "Redirect thiếu Location header."
            current_url = urljoin(current_url, location)
            continue

        if resp.status_code >= 400:
            return None, f"HTTP {resp.status_code} khi tải PDF."

        content_type = (resp.headers.get("Content-Type") or "").lower()
        body = resp.content
        if len(body) > max_bytes:
            return None, "File PDF vượt quá dung lượng cho phép."
        if not body.startswith(b"%PDF-"):
            if "text/html" in content_type or b"<html" in body[:512].lower():
                return None, "URL trả về trang HTML/Paywall thay vì file PDF."
            return None, "Nội dung tải về không có magic bytes %PDF-."
        return body, None

    return None, "Quá nhiều lần chuyển hướng (redirect loop)."


async def download_single_pdf(
    paper: Paper,
    settings: Settings,
    client: httpx.AsyncClient,
    resolver: ResolverFn = socket.getaddrinfo,
) -> tuple[bool, Path | None, str | None]:
    max_bytes = settings.max_pdf_size_mb * 1024 * 1024
    last_error: str | None = None

    if paper.oa_url:
        data, err = await _fetch_pdf_with_redirect_ssrf_guard(
            paper.oa_url, client=client, max_bytes=max_bytes, resolver=resolver
        )
        if data is not None:
            dest = get_project_pdf_path(settings, paper.project_id, paper.id)
            tmp_path = dest.with_suffix(".pdf.tmp")
            tmp_path.write_bytes(data)
            os.replace(tmp_path, dest)
            return True, dest, None
        last_error = err

    email = settings.effective_unpaywall_email
    if paper.doi and email and email.strip():
        upw_url = await resolve_unpaywall_pdf_url(paper.doi, email.strip(), client)
        if upw_url and upw_url != paper.oa_url:
            data, err = await _fetch_pdf_with_redirect_ssrf_guard(
                upw_url, client=client, max_bytes=max_bytes, resolver=resolver
            )
            if data is not None:
                dest = get_project_pdf_path(settings, paper.project_id, paper.id)
                tmp_path = dest.with_suffix(".pdf.tmp")
                tmp_path.write_bytes(data)
                os.replace(tmp_path, dest)
                return True, dest, None
            if err:
                last_error = err

    if last_error:
        return False, None, last_error
    return False, None, "Không có link Open Access PDF (cần tải thủ công)."


async def execute_pdf_download_job(
    job_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    client: httpx.AsyncClient | None = None,
    resolver: ResolverFn = socket.getaddrinfo,
) -> None:
    with session_factory() as db:
        job = db.get(ModuleJob, job_id)
        if job is None:
            return
        job.status = "running"
        job.started_at = utcnow()
        stmt = select(Paper).where(
            Paper.project_id == job.project_id,
            Paper.deleted_at.is_(None),
            Paper.screening_status == "include",
        )
        if job.paper_ids:
            stmt = stmt.where(Paper.id.in_(job.paper_ids))
        else:
            stmt = stmt.where(Paper.pdf_path.is_(None))
        target_ids = [p.id for p in db.execute(stmt.order_by(Paper.id.asc())).scalars().all()]
        job.progress_json = {
            "total": len(target_ids),
            "processed": 0,
            "oa_downloaded": 0,
            "manual_needed": 0,
        }
        db.commit()

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=20.0)
    oa_downloaded = 0
    manual_needed = 0
    processed = 0

    try:
        for pid in target_ids:
            with session_factory() as db:
                paper = db.get(Paper, pid)
                if paper is None or paper.deleted_at is not None:
                    continue
                ok, dest, err = await download_single_pdf(
                    paper, settings, http_client, resolver=resolver
                )
                if ok and dest is not None:
                    paper.pdf_path = str(dest)
                    paper.pdf_error = None
                    paper.status = "oa_downloaded"
                    sync_pdf_to_library(db, paper, settings.data_dir, settings)
                    oa_downloaded += 1
                else:
                    paper.pdf_error = err
                    paper.status = "manual_needed"
                    manual_needed += 1
                processed += 1

                job = db.get(ModuleJob, job_id)
                if job is not None:
                    job.progress_json = {
                        "total": len(target_ids),
                        "processed": processed,
                        "oa_downloaded": oa_downloaded,
                        "manual_needed": manual_needed,
                    }
                db.commit()

        with session_factory() as db:
            job = db.get(ModuleJob, job_id)
            if job is not None:
                job.status = "done"
                job.finished_at = utcnow()
                db.commit()
    except Exception as exc:
        with session_factory() as db:
            job = db.get(ModuleJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error = str(exc)
                job.finished_at = utcnow()
                db.commit()
    finally:
        if owns_client:
            await http_client.aclose()
