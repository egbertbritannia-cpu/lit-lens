from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_db_engine, create_session_factory
from app.main import create_app
from app.models import Paper
from app.schemas import SchemaField
from app.services.pdf_parser import parse_pdf_to_markdown


def _create_text_pdf(dest: Path) -> None:
    doc = fitz.open()
    for page_idx in range(1, 3):
        page = doc.new_page()
        text = (
            f"Section {page_idx}: Multimodal Transformer for Sepsis Detection\n\n"
            "We evaluate MedFuse-T on MIMIC-IV and eICU cohorts with 68,420 ICU stays. "
            "The model achieves AUROC 0.914 six hours before clinical onset and reduces false alarms. "
            "Limitations include sparse clinical notes and lack of prospective validation."
        )
        page.insert_text((72, 72), text, fontsize=11)
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest))
    doc.close()


def _create_scanned_blank_pdf(dest: Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    # Draw a rectangle simulating an image-only scan with zero text layer
    page.draw_rect(fitz.Rect(50, 50, 400, 400), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest))
    doc.close()


def test_pymupdf_extracts_markdown_from_real_generated_text_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "text_paper.pdf"
    _create_text_pdf(pdf_path)

    parsed = parse_pdf_to_markdown(pdf_path, min_chars=100, max_chars=120000)
    assert parsed.page_count == 2
    assert "Multimodal Transformer" in parsed.markdown
    assert "MIMIC-IV" in parsed.markdown
    assert parsed.truncated_for_llm is False


def test_scanned_pdf_marks_ocr_needed_and_skips_llm(test_settings: Settings) -> None:
    class SpyExtractor:
        def __init__(self) -> None:
            self.call_count = 0

        async def extract(
            self, _markdown_text: str, _schema_fields: list[SchemaField]
        ) -> dict[str, Any]:
            self.call_count += 1
            return {}

    app = create_app(test_settings)
    spy = SpyExtractor()
    app.state.paper_extractor = spy

    with TestClient(app) as client:
        pid = client.get("/api/v1/projects").json()[0]["id"]
        pdf_path = test_settings.data_dir / "projects" / str(pid) / "pdfs" / "scan.pdf"
        _create_scanned_blank_pdf(pdf_path)

        engine = create_db_engine(test_settings.database_url)
        SessionLocal = create_session_factory(engine)
        with SessionLocal() as db:
            paper = Paper(
                project_id=pid,
                doi="10.1000/scan",
                title="Scanned PDF Paper",
                title_norm="scanned pdf paper",
                screening_status="include",
                status="manual_uploaded",
                pdf_path=str(pdf_path),
            )
            db.add(paper)
            db.commit()
            paper_id = paper.id
        engine.dispose()

        resp = client.post(f"/api/v1/projects/{pid}/papers/{paper_id}/extract")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ocr_needed"
        assert "Cần OCR" in (body["extraction_error"] or "")
        assert spy.call_count == 0


def test_dynamic_schema_extraction_retries_and_manual_edit(
    test_settings: Settings,
) -> None:
    class FlakyDynamicExtractor:
        def __init__(self) -> None:
            self.calls = 0

        async def extract(
            self, _markdown_text: str, schema_fields: list[SchemaField]
        ) -> dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                # Missing required fields -> triggers retry
                return {"doi": "10.1000/dyn"}
            result: dict[str, Any] = {}
            for sf in schema_fields:
                if sf.type == "string[]":
                    result[sf.key] = ["AUROC 0.914", "Reduced false alarms"]
                elif sf.type == "number":
                    result[sf.key] = 68420
                elif sf.type == "boolean":
                    result[sf.key] = True
                else:
                    result[sf.key] = f"Extracted {sf.key}"
            return result

    app = create_app(test_settings)
    fake_ext = FlakyDynamicExtractor()
    app.state.paper_extractor = fake_ext

    with TestClient(app) as client:
        proj = client.get("/api/v1/projects").json()[0]
        pid = proj["id"]
        detail = client.get(f"/api/v1/projects/{pid}").json()

        # Add custom fields to project's dynamic schema
        custom_schema = list(detail["extraction_schema"]) + [
            {
                "key": "sample_size",
                "label": "Cỡ mẫu",
                "type": "string",
                "required": True,
                "description": "Số lượng bệnh nhân",
            },
            {
                "key": "metrics",
                "label": "Chỉ số",
                "type": "string[]",
                "required": True,
                "description": "Các chỉ số đánh giá",
            },
        ]
        patch_proj = client.patch(
            f"/api/v1/projects/{pid}", json={"extraction_schema": custom_schema}
        )
        assert patch_proj.status_code == 200
        new_hash = patch_proj.json()["extraction_schema_hash"]

        pdf_path = test_settings.data_dir / "projects" / str(pid) / "pdfs" / "dyn.pdf"
        _create_text_pdf(pdf_path)

        engine = create_db_engine(test_settings.database_url)
        SessionLocal = create_session_factory(engine)
        with SessionLocal() as db:
            paper = Paper(
                project_id=pid,
                doi="10.1000/dyn",
                title="Dynamic Schema Study",
                title_norm="dynamic schema study",
                screening_status="include",
                status="oa_downloaded",
                pdf_path=str(pdf_path),
            )
            db.add(paper)
            db.commit()
            paper_id = paper.id
        engine.dispose()

        ext_resp = client.post(f"/api/v1/projects/{pid}/papers/{paper_id}/extract")
        assert ext_resp.status_code == 200
        ext_body = ext_resp.json()
        assert fake_ext.calls == 2
        assert ext_body["status"] == "extracted"
        assert ext_body["extraction_schema_hash"] == new_hash
        assert ext_body["extracted_json"]["sample_size"] == "Extracted sample_size"
        assert isinstance(ext_body["extracted_json"]["metrics"], list)
        assert "Multimodal Transformer" in ext_body["markdown_content"]

        # Manual JSON edit with missing required field -> 422
        bad_edit = client.patch(
            f"/api/v1/projects/{pid}/papers/{paper_id}/extraction",
            json={"extracted_json": {"doi": "10.1000/dyn"}},
        )
        assert bad_edit.status_code == 422
        assert bad_edit.json()["code"] == "INVALID_EXTRACTION_JSON"

        # Valid manual JSON edit -> persists & sets extraction_edited=True
        updated_json = dict(ext_body["extracted_json"])
        updated_json["sample_size"] = "68,420 ICU stays (verified)"
        good_edit = client.patch(
            f"/api/v1/projects/{pid}/papers/{paper_id}/extraction",
            json={"extracted_json": updated_json},
        )
        assert good_edit.status_code == 200
        assert good_edit.json()["extraction_edited"] is True
        assert (
            good_edit.json()["extracted_json"]["sample_size"]
            == "68,420 ICU stays (verified)"
        )
