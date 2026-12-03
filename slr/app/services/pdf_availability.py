"""Shared check for PDF paths served by the application."""
import os
from pathlib import Path

from sqlalchemy.orm import Session


def pdf_is_available(path: str | None, data_dir: Path | None) -> bool:
    if not path:
        return False
    from app.services.file_storage import drive_file_id
    if drive_file_id(path):
        # Remote references survive restarts. Access is checked when opening the file.
        return True
    try:
        candidate = Path(path)
        if data_dir is not None:
            root = os.path.normcase(os.path.abspath(data_dir))
            if os.path.normcase(os.path.commonpath((os.path.abspath(path), root))) != root:
                return False
        if not candidate.is_file():
            return False
        resolved = candidate.resolve()
        if data_dir is not None and not resolved.is_relative_to(data_dir.resolve()):
            return False
        with resolved.open("rb"):
            return True
    except (OSError, ValueError):
        return False


def session_data_dir(db: Session) -> Path | None:
    value = db.info.get("data_dir")
    return Path(value) if value is not None else None
