from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = data_dir / "test_litlens.db"
    return Settings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        data_dir=data_dir,
        gemini_api_key="test-gemini-key",
        openalex_email="researcher@example.org",
        unpaywall_email="researcher@example.org",
        semantic_scholar_api_key="test-s2-key",
        store_raw_json=False,
        scrape_hard_safety_cap=100,
        max_pdf_size_mb=10,
        min_extractable_chars=100,
        max_extraction_chars=120000,
    )


@pytest.fixture()
def db_session(test_settings: Settings) -> Generator[Session, None, None]:
    engine = create_db_engine(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    app = create_app(test_settings)
    with TestClient(app) as c:
        yield c
