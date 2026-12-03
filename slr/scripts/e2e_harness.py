from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import uvicorn

ROOT_SLR = Path(__file__).resolve().parents[1]
if str(ROOT_SLR) not in sys.path:
    sys.path.insert(0, str(ROOT_SLR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.schemas import ExpandQueryResponse, SchemaField  # noqa: E402
from app.services.interfaces import PageBatch, SourceSearchParams  # noqa: E402
from app.services.normalize import PaperCandidate  # noqa: E402


class _FakeQueryExpander:
    async def expand(self, keyword: str, language: str = "en") -> ExpandQueryResponse:
        return ExpandQueryResponse(
            boolean_query='("sepsis" OR "septic shock") AND "machine learning"',
            concept_groups=[["sepsis", "septic shock"], ["machine learning"]],
            notes=f"Deterministic E2E expansion ({language}) for: {keyword}",
        )


class _FakeSourceClient:
    def __init__(self, source_name: str) -> None:
        self.source_name = source_name  # type: ignore[assignment]

    async def search(self, _params: SourceSearchParams) -> AsyncIterator[PageBatch]:
        if self.source_name == "openalex":
            yield PageBatch(
                source="openalex",
                candidates=[
                    PaperCandidate(
                        source="openalex",
                        source_id="W_e2e_1",
                        doi="10.1000/e2e-inc-1",
                        title="E2E Included Sepsis Transformer",
                        year=2025,
                        authors=["Alice Nguyen", "Bob Tran"],
                        venue="Nature Medicine",
                        abstract=(
                            "Multimodal transformer for early sepsis detection in ICU patients."
                        ),
                        citations=85,
                        is_open_access=False,
                        oa_url=None,
                    ),
                    PaperCandidate(
                        source="openalex",
                        source_id="W_e2e_2",
                        doi="10.1000/e2e-exc-2",
                        title="E2E Excluded Animal Study",
                        year=2024,
                        authors=["Carl Lee"],
                        venue="Preclinical Journal",
                        abstract="Mouse model sepsis study.",
                        citations=12,
                        is_open_access=False,
                        oa_url=None,
                    ),
                ],
                fetched_count=2,
                total_available=2,
                api_version="e2e-stub",
                called_at="2026-12-02T00:00:00Z",
            )
        else:
            yield PageBatch(
                source="semantic_scholar",
                candidates=[
                    PaperCandidate(
                        source="semantic_scholar",
                        source_id="S2_e2e_1",
                        doi="10.1000/e2e-inc-1",
                        title="E2E Included Sepsis Transformer",
                        year=2025,
                        authors=["Alice Nguyen", "Bob Tran"],
                        venue="Nature Medicine",
                        abstract="Duplicate record merged by DOI.",
                        citations=90,
                        is_open_access=False,
                        oa_url=None,
                    )
                ],
                fetched_count=1,
                total_available=1,
                api_version="e2e-stub",
                called_at="2026-12-02T00:00:00Z",
            )


class _FakePaperExtractor:
    async def extract(
        self,
        markdown_text: str,
        schema_fields: list[SchemaField],
    ) -> dict[str, Any]:
        assert len(markdown_text.strip()) >= 200
        payload: dict[str, Any] = {}
        for sf in schema_fields:
            if sf.key == "doi":
                payload[sf.key] = "10.1000/e2e-inc-1"
            elif sf.key == "sample_size":
                payload[sf.key] = "68,420 ICU stays"
            elif sf.type == "string[]":
                payload[sf.key] = ["AUROC 0.914", "PyMuPDF parsed"]
            elif sf.type == "number":
                payload[sf.key] = 68420
            elif sf.type == "boolean":
                payload[sf.key] = True
            else:
                payload[sf.key] = f"Extracted {sf.key}"
        return payload


def main() -> None:
    tmp_dir = tempfile.TemporaryDirectory(prefix="litlens_e2e_")
    data_dir = Path(os.environ.get("LITLENS_E2E_DIR", tmp_dir.name))
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "litlens_e2e.db"

    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        data_dir=data_dir,
        cors_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    )
    app = create_app(settings)
    app.state.query_expander = _FakeQueryExpander()
    app.state.source_client_factory = lambda src, _s: _FakeSourceClient(src)
    app.state.paper_extractor = _FakePaperExtractor()

    host = os.environ.get("LITLENS_E2E_HOST", "127.0.0.1")
    port = int(os.environ.get("LITLENS_E2E_PORT", "8000"))
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        tmp_dir.cleanup()


if __name__ == "__main__":
    main()
