from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT_SLR = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT_SLR.parent
if str(ROOT_SLR) not in sys.path:
    sys.path.insert(0, str(ROOT_SLR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        app = create_app(
            Settings(
                database_url=f"sqlite:///{(tmp_dir / 'openapi.db').as_posix()}",
                data_dir=tmp_dir,
            )
        )
        schema = app.openapi()
    out_path = REPO_ROOT / "contracts" / "openapi.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(schema, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Exported OpenAPI schema to {out_path}")


if __name__ == "__main__":
    main()
