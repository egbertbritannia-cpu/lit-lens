from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.schemas import HealthResponse, HealthServices

router = APIRouter(tags=["health"])


def _check_data_dir_writable(data_dir: Path) -> bool:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        probe = data_dir / ".healthcheck_write"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


@router.get("/health", response_model=HealthResponse)
def health_check(request: Request, db: Session = Depends(get_db)) -> HealthResponse:
    settings: Settings = request.app.state.settings
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    writable = _check_data_dir_writable(settings.data_dir)
    services = HealthServices(
        storage_configured=settings.storage_configured,
        gemini_configured=bool(settings.gemini_api_key and settings.gemini_api_key.strip()),
        openalex_polite_pool=bool(settings.openalex_email and settings.openalex_email.strip()),
        unpaywall_configured=bool(
            settings.effective_unpaywall_email and settings.effective_unpaywall_email.strip()
        ),
        semantic_scholar_key_configured=bool(
            settings.semantic_scholar_api_key and settings.semantic_scholar_api_key.strip()
        ),
        data_dir_writable=writable,
    )
    status = "ok" if db_ok and writable else "degraded"
    return HealthResponse(status=status, db_ok=db_ok, services=services)
