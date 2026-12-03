from __future__ import annotations

from typing import cast

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.config import Settings
from app.db import get_db
from app.services.papers_compat import sync_pdf_to_library
from app.services.file_storage import pdf_response
from app.errors import AppError
from app.models import ModuleJob, Paper, Project
from app.routers.papers import paper_to_summary
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import ModuleJobDetail, PaperSummary, RunStatus, StartJobRequest
from app.services.pdf_downloader import (
    ResolverFn,
    execute_pdf_download_job,
    save_manual_pdf_upload,
)

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    tags=["pdfs"],
    responses=COMMON_ERROR_RESPONSES,
)


def _job_to_detail(job: ModuleJob) -> ModuleJobDetail:
    return ModuleJobDetail(
        id=job.id,
        project_id=job.project_id,
        job_type="pdf_download" if job.job_type == "pdf_download" else "extraction",
        status=cast(RunStatus, job.status),
        paper_ids=list(job.paper_ids) if job.paper_ids is not None else None,
        progress_json=dict(job.progress_json),
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


@router.post(
    "/pdfs/download",
    response_model=ModuleJobDetail,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_pdf_download(
    project_id: int,
    background_tasks: BackgroundTasks,
    request: Request,
    body: StartJobRequest | None = None,
    db: Session = Depends(get_db),
) -> ModuleJobDetail:
    if db.get(Project, project_id) is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")

    job = ModuleJob(
        project_id=project_id,
        job_type="pdf_download",
        status="queued",
        paper_ids=body.paper_ids if body else None,
        progress_json={"total": 0, "processed": 0, "oa_downloaded": 0, "manual_needed": 0},
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    session_factory: sessionmaker[Session] = request.app.state.session_factory
    settings: Settings = request.app.state.settings
    http_client: httpx.AsyncClient | None = getattr(request.app.state, "pdf_http_client", None)
    resolver: ResolverFn | None = getattr(request.app.state, "pdf_dns_resolver", None)
    if resolver is not None:
        background_tasks.add_task(
            execute_pdf_download_job, job.id, session_factory, settings, http_client, resolver
        )
    else:
        background_tasks.add_task(
            execute_pdf_download_job, job.id, session_factory, settings, http_client
        )
    return _job_to_detail(job)


@router.get("/pdfs/jobs/{job_id}", response_model=ModuleJobDetail)
def get_pdf_job(
    project_id: int, job_id: int, db: Session = Depends(get_db)
) -> ModuleJobDetail:
    job = db.execute(
        select(ModuleJob).where(
            ModuleJob.id == job_id,
            ModuleJob.project_id == project_id,
            ModuleJob.job_type == "pdf_download",
        )
    ).scalar_one_or_none()
    if job is None:
        raise AppError(404, "JOB_NOT_FOUND", f"Không tìm thấy tác vụ tải PDF #{job_id}.")
    return _job_to_detail(job)


@router.post("/papers/{paper_id}/pdf", response_model=PaperSummary)
async def upload_manual_pdf(
    project_id: int,
    paper_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> PaperSummary:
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
            "Chỉ có thể tải PDF lên cho bài báo đã sàng lọc 'Giữ (Include)'.",
        )

    settings: Settings = request.app.state.settings
    data = await file.read()
    dest = save_manual_pdf_upload(paper, data, settings)
    paper.pdf_path = str(dest)
    paper.pdf_error = None
    paper.status = "manual_uploaded"
    sync_pdf_to_library(db, paper, settings.data_dir, settings)
    db.commit()
    db.refresh(paper)
    return paper_to_summary(paper)


@router.get("/papers/{paper_id}/pdf")
def get_paper_pdf(
    project_id: int,
    paper_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> FileResponse:
    paper = db.execute(
        select(Paper).where(
            Paper.id == paper_id,
            Paper.project_id == project_id,
            Paper.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if paper is None:
        from app.services.papers_compat import merged_paper_history
        history = merged_paper_history(db, project_id, paper_id, active_only=True)
        if history is not None and history.get("deleted_at") is None:
            paper = db.execute(select(Paper).where(Paper.id == paper_id, Paper.project_id == project_id)).scalar_one_or_none()
    if paper is None or not paper.pdf_path:
        raise AppError(404, "PDF_NOT_FOUND", "Bài báo chưa có file PDF.")
    settings: Settings = request.app.state.settings
    return pdf_response(paper.pdf_path, settings, f"{paper.id}.pdf")
