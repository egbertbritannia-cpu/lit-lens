from __future__ import annotations

import json
from pathlib import Path

from app.config import Settings
from app.main import create_app


def test_openapi_contract_up_to_date(tmp_path: Path) -> None:
    contract_path = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"
    assert contract_path.exists(), f"Missing OpenAPI contract at {contract_path}"
    committed = json.loads(contract_path.read_text(encoding="utf-8"))
    app = create_app(
        Settings(
            database_url=f"sqlite:///{(tmp_path / 'contract.db').as_posix()}",
            data_dir=tmp_path,
        )
    )
    generated = app.openapi()
    assert committed == generated
