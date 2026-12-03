from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import get_db
from app.errors import AppError
from app.models import Project, SearchRun
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import CreateRunRequest, CreateRunResponse, RunDetail, RunStatus
from app.services.scrape_runner import (
    ClientFactory,
    create_search_run,
    execute_scrape_run,
    run_to_detail,
)

router = APIRouter(prefix="/api/v1", tags=["runs"], responses=COMMON_ERROR_RESPONSES)


@router.post(
    "/projects/{project_id}/runs",
    response_model=CreateRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_run(
    project_id: int,
    body: CreateRunRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
) -> CreateRunResponse:
    run = create_search_run(db, project_id, body)
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    settings: Settings = request.app.state.settings
    client_factory: ClientFactory | None = getattr(
        request.app.state, "source_client_factory", None
    )
    background_tasks.add_task(
        execute_scrape_run, run.id, session_factory, settings, client_factory
    )
    run_status: RunStatus = run.status  # type: ignore[assignment]
    return CreateRunResponse(run_id=run.id, status=run_status)


@router.get("/projects/{project_id}/runs", response_model=list[RunDetail])
def list_runs(project_id: int, db: Session = Depends(get_db)) -> list[RunDetail]:
    if db.get(Project, project_id) is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")
    runs = (
        db.execute(
            select(SearchRun)
            .where(SearchRun.project_id == project_id)
            .order_by(SearchRun.created_at.desc(), SearchRun.id.desc())
        )
        .scalars()
        .all()
    )
    return [run_to_detail(r) for r in runs]


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: int, db: Session = Depends(get_db)) -> RunDetail:
    run = db.get(SearchRun, run_id)
    if run is None:
        raise AppError(404, "RUN_NOT_FOUND", f"Không tìm thấy lượt chạy #{run_id}.")
    return run_to_detail(run)


@router.post("/runs/{run_id}/cancel", response_model=RunDetail)
def cancel_run(run_id: int, db: Session = Depends(get_db)) -> RunDetail:
    run = db.get(SearchRun, run_id)
    if run is None:
        raise AppError(404, "RUN_NOT_FOUND", f"Không tìm thấy lượt chạy #{run_id}.")
    if run.status in ("queued", "running"):
        run.cancel_requested = True
        if run.status == "queued":
            run.status = "cancelled"
        db.commit()
        db.refresh(run)
    return run_to_detail(run)
