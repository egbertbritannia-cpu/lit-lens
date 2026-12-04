from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=os.getenv("LITLENS_ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///./data/litlens.db"
    data_dir: Path = Path("./data")
    storage_backend: Literal["local", "google_drive"] = "local"
    google_drive_folder_id: str | None = None
    google_drive_client_id: str | None = None
    google_drive_client_secret: str | None = None
    google_drive_refresh_token: str | None = None
    require_api_key: bool = False
    api_access_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_api_key: str | None = None
    openalex_email: str | None = None
    unpaywall_email: str | None = None
    semantic_scholar_api_key: str | None = None
    store_raw_json: bool = False
    scrape_hard_safety_cap: int = 10000
    max_pdf_size_mb: int = 50
    min_extractable_chars: int = 200
    max_extraction_chars: int = 120000
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    @property
    def storage_configured(self) -> bool:
        return self.storage_backend == "local" or all((
            self.google_drive_folder_id, self.google_drive_client_id,
            self.google_drive_client_secret, self.google_drive_refresh_token,
        ))

    @property
    def effective_unpaywall_email(self) -> str | None:
        return self.unpaywall_email or self.openalex_email
