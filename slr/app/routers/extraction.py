from __future__ import annotations

from typing import cast

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.config import Settings
from app.db import get_db
from app.errors import AppError
from app.models import ModuleJob, Paper, Project
from app.routers.papers import paper_to_detail
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import (
    ModuleJobDetail,
    PaperDetail,
    RunStatus,
    SchemaField,
    StartJobRequest,
    UpdateExtractionRequest,
)
from app.services.extractor import (
    GeminiPaperExtractor,
    execute_batch_extraction_job,
    extract_paper_record,
    validate_extracted_payload,
)
from app.services.interfaces import PaperExtractor
from app.services.papers_compat import sync_screening_to_link

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    tags=["extraction"],
    responses=COMMON_ERROR_RESPONSES,
)


def _resolve_extractor(request: Request) -> PaperExtractor:
    override: PaperExtractor | None = getattr(request.app.state, "paper_extractor", None)
    if override is not None:
        return override
    settings: Settings = request.app.state.settings
    if not settings.gemini_api_key or not settings.gemini_api_key.strip():
        raise AppError(
            status_code=503,
            code="LLM_NOT_CONFIGURED",
            message="Chưa cấu hình GEMINI_API_KEY trong .env để bóc tách PDF.",
        )
    return GeminiPaperExtractor(api_key=settings.gemini_api_key.strip(), model=settings.gemini_model)


def _job_to_detail(job: ModuleJob) -> ModuleJobDetail:
    return ModuleJobDetail(
        id=job.id,
        project_id=job.project_id,
        job_type="extraction",
        status=cast(RunStatus, job.status),
        paper_ids=list(job.paper_ids) if job.paper_ids is not None else None,
        progress_json=dict(job.progress_json),
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


@router.post("/papers/{paper_id}/extract", response_model=PaperDetail)
async def extract_single_paper(
    project_id: int,
    paper_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> PaperDetail:
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")
    paper = db.execute(
        select(Paper)
        .options(selectinload(Paper.sources))
        .where(
            Paper.id == paper_id,
            Paper.project_id == project_id,
            Paper.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if paper is None:
        raise AppError(404, "PAPER_NOT_FOUND", f"Không tìm thấy bài báo #{paper_id}.")
    if paper.screening_status != "include":
        raise AppError(
            409,
            "PAPER_NOT_INCLUDED",
            "Chỉ có thể bóc tách bài báo đã sàng lọc 'Giữ (Include)'.",
        )

    extractor = _resolve_extractor(request)
    settings: Settings = request.app.state.settings
    updated = await extract_paper_record(db, project, paper, settings, extractor)
    return paper_to_detail(updated)


@router.post(
    "/extract",
    response_model=ModuleJobDetail,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_batch_extraction(
    project_id: int,
    background_tasks: BackgroundTasks,
    request: Request,
    body: StartJobRequest | None = None,
    db: Session = Depends(get_db),
) -> ModuleJobDetail:
    if db.get(Project, project_id) is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")

    extractor = _resolve_extractor(request)
    job = ModuleJob(
        project_id=project_id,
        job_type="extraction",
        status="queued",
        paper_ids=body.paper_ids if body else None,
        progress_json={"total": 0, "processed": 0, "extracted": 0, "ocr_needed": 0, "failed": 0},
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    session_factory: sessionmaker[Session] = request.app.state.session_factory
    settings: Settings = request.app.state.settings
    background_tasks.add_task(
        execute_batch_extraction_job, job.id, session_factory, settings, extractor
    )
    return _job_to_detail(job)


@router.get("/extract/jobs/{job_id}", response_model=ModuleJobDetail)
def get_extraction_job(
    project_id: int, job_id: int, db: Session = Depends(get_db)
) -> ModuleJobDetail:
    job = db.execute(
        select(ModuleJob).where(
            ModuleJob.id == job_id,
            ModuleJob.project_id == project_id,
            ModuleJob.job_type == "extraction",
        )
    ).scalar_one_or_none()
    if job is None:
        raise AppError(404, "JOB_NOT_FOUND", f"Không tìm thấy tác vụ bóc tách #{job_id}.")
    return _job_to_detail(job)


@router.patch("/papers/{paper_id}/extraction", response_model=PaperDetail)
def update_paper_extraction(
    project_id: int,
    paper_id: int,
    body: UpdateExtractionRequest,
    db: Session = Depends(get_db),
) -> PaperDetail:
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")
    paper = db.execute(
        select(Paper)
        .options(selectinload(Paper.sources))
        .where(
            Paper.id == paper_id,
            Paper.project_id == project_id,
            Paper.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if paper is None:
        raise AppError(404, "PAPER_NOT_FOUND", f"Không tìm thấy bài báo #{paper_id}.")

    schema_fields = [SchemaField.model_validate(item) for item in project.extraction_schema]
    validated = validate_extracted_payload(body.extracted_json, schema_fields)
    paper.extracted_json = validated
    paper.extraction_schema_hash = project.extraction_schema_hash
    paper.extraction_edited = True
    paper.extraction_error = None
    paper.status = "extracted"
    sync_screening_to_link(db, paper)
    db.commit()
    db.refresh(paper)
    return paper_to_detail(paper)
