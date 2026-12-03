from __future__ import annotations

import asyncio
import json
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.errors import AppError
from app.models import ModuleJob, Paper, Project, utcnow
from app.schemas import SchemaField
from app.services.interfaces import PaperExtractor
from app.services.pdf_parser import ScannedPdfError, parse_pdf_to_markdown
from app.services.papers_compat import sync_screening_to_link
from app.services.file_storage import materialize_file


def build_dynamic_pydantic_model(schema_fields: list[SchemaField]) -> type[BaseModel]:
    field_defs: dict[str, Any] = {}
    type_map: dict[str, Any] = {
        "string": str,
        "string[]": list[str],
        "number": float,
        "boolean": bool,
    }
    for sf in schema_fields:
        py_type = type_map.get(sf.type, str)
        desc = sf.description or sf.label
        if sf.required:
            field_defs[sf.key] = (py_type, Field(..., description=desc))
        else:
            field_defs[sf.key] = (py_type | None, Field(default=None, description=desc))

    model: type[BaseModel] = create_model(
        "DynamicPaperExtraction",
        __config__=ConfigDict(extra="forbid"),
        **field_defs,
    )
    return model


def validate_extracted_payload(
    payload: dict[str, Any], schema_fields: list[SchemaField]
) -> dict[str, Any]:
    model_cls = build_dynamic_pydantic_model(schema_fields)
    try:
        validated = model_cls.model_validate(payload)
    except ValidationError as exc:
        raise AppError(
            status_code=422,
            code="INVALID_EXTRACTION_JSON",
            message="JSON bóc tách không khớp với Dynamic Schema của dự án.",
            details=exc.errors(),
        ) from exc
    return validated.model_dump()


class GeminiPaperExtractor:
    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    def _call_sync(
        self,
        markdown_text: str,
        schema_fields: list[SchemaField],
        extra_feedback: str | None = None,
    ) -> dict[str, Any]:
        dynamic_model = build_dynamic_pydantic_model(schema_fields)
        system_prompt = (
            "You are a scientific literature extraction assistant. "
            "Extract structured information strictly from the provided paper Markdown. "
            "If a required string field cannot be found in the text, state 'Not reported in text'. "
            "Return valid JSON matching the exact schema."
        )
        prompt = f"Paper Markdown:\n\n{markdown_text}"
        if extra_feedback:
            prompt = f"Fix previous JSON validation errors: {extra_feedback}\n\n{prompt}"

        resp = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=dynamic_model,
                temperature=0.1,
            ),
        )
        raw_text = resp.text or ""
        data: Any = json.loads(raw_text)
        if not isinstance(data, dict):
            raise ValueError("Gemini output was not a JSON object")
        return validate_extracted_payload(data, schema_fields)

    async def extract(
        self,
        markdown_text: str,
        schema_fields: list[SchemaField],
    ) -> dict[str, Any]:
        return await extract_with_retries(
            lambda feedback: asyncio.to_thread(
                self._call_sync, markdown_text, schema_fields, feedback
            ),
            schema_fields=schema_fields,
        )


async def extract_with_retries(
    invoke: Any,
    schema_fields: list[SchemaField],
    max_retries: int = 2,
) -> dict[str, Any]:
    feedback: str | None = None
    last_err: Exception | None = None
    for _ in range(max_retries + 1):
        try:
            raw_dict = await invoke(feedback)
            return validate_extracted_payload(raw_dict, schema_fields)
        except (AppError, ValidationError, ValueError, json.JSONDecodeError) as exc:
            last_err = exc
            feedback = str(exc)

    raise AppError(
        status_code=502,
        code="EXTRACTOR_INVALID_OUTPUT",
        message="AI bóc tách JSON sai cấu trúc schema sau nhiều lần thử.",
        details={"error": str(last_err)},
    )


async def run_extractor_with_retries(
    extractor: PaperExtractor,
    markdown_text: str,
    schema_fields: list[SchemaField],
) -> dict[str, Any]:
    if isinstance(extractor, GeminiPaperExtractor):
        return await extractor.extract(markdown_text, schema_fields)
    return await extract_with_retries(
        lambda _fb: extractor.extract(markdown_text, schema_fields),
        schema_fields=schema_fields,
    )


async def extract_paper_record(
    db: Session,
    project: Project,
    paper: Paper,
    settings: Settings,
    extractor: PaperExtractor,
) -> Paper:
    if not paper.pdf_path:
        raise AppError(409, "MISSING_PDF", "Bài báo chưa có file PDF để bóc tách.")
    stored_path = paper.pdf_path

    try:
        def parse_stored_pdf() -> Any:
            with materialize_file(stored_path, settings) as pdf_path:
                return parse_pdf_to_markdown(pdf_path, settings.min_extractable_chars,
                                             settings.max_extraction_chars)
        parsed = await asyncio.to_thread(parse_stored_pdf)
    except ScannedPdfError as exc:
        paper.status = "ocr_needed"
        paper.extraction_error = str(exc)
        paper.markdown_content = None
        sync_screening_to_link(db, paper)
        db.commit()
        db.refresh(paper)
        return paper

    paper.markdown_content = parsed.markdown
    paper.truncated_for_llm = parsed.truncated_for_llm
    schema_fields = [SchemaField.model_validate(item) for item in project.extraction_schema]

    extracted = await run_extractor_with_retries(
        extractor, parsed.markdown, schema_fields
    )
    paper.extracted_json = extracted
    paper.extraction_schema_hash = project.extraction_schema_hash
    paper.extraction_edited = False
    paper.extraction_error = None
    paper.status = "extracted"
    sync_screening_to_link(db, paper)
    db.commit()
    db.refresh(paper)
    return paper


async def execute_batch_extraction_job(
    job_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    extractor: PaperExtractor,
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
            Paper.pdf_path.is_not(None),
        )
        if job.paper_ids:
            stmt = stmt.where(Paper.id.in_(job.paper_ids))
        else:
            stmt = stmt.where(Paper.status != "extracted")
        target_ids = [p.id for p in db.execute(stmt.order_by(Paper.id.asc())).scalars().all()]
        job.progress_json = {
            "total": len(target_ids),
            "processed": 0,
            "extracted": 0,
            "ocr_needed": 0,
            "failed": 0,
        }
        db.commit()

    processed = 0
    extracted_cnt = 0
    ocr_cnt = 0
    failed_cnt = 0

    try:
        for pid in target_ids:
            with session_factory() as db:
                project = db.get(Project, job.project_id)
                paper = db.get(Paper, pid)
                if project is None or paper is None or paper.deleted_at is not None:
                    continue
                try:
                    updated = await extract_paper_record(
                        db, project, paper, settings, extractor
                    )
                    if updated.status == "extracted":
                        extracted_cnt += 1
                    elif updated.status == "ocr_needed":
                        ocr_cnt += 1
                except Exception as exc:
                    paper.extraction_error = str(exc)
                    failed_cnt += 1
                processed += 1

                job_row = db.get(ModuleJob, job_id)
                if job_row is not None:
                    job_row.progress_json = {
                        "total": len(target_ids),
                        "processed": processed,
                        "extracted": extracted_cnt,
                        "ocr_needed": ocr_cnt,
                        "failed": failed_cnt,
                    }
                db.commit()

        with session_factory() as db:
            job_row = db.get(ModuleJob, job_id)
            if job_row is not None:
                job_row.status = "partial" if failed_cnt > 0 and extracted_cnt > 0 else ("failed" if failed_cnt == len(target_ids) and len(target_ids) > 0 else "done")
                job_row.finished_at = utcnow()
                db.commit()
    except Exception as exc:
        with session_factory() as db:
            job_row = db.get(ModuleJob, job_id)
            if job_row is not None:
                job_row.status = "failed"
                job_row.error = str(exc)
                job_row.finished_at = utcnow()
                db.commit()
