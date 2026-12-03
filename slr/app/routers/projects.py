from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import (
    CreateProjectRequest,
    DuplicateProjectRequest,
    ProjectDetail,
    ProjectSummary,
    UpdateProjectRequest,
)
from app.services import projects as project_service

router = APIRouter(prefix="/api/v1/projects", tags=["projects"], responses=COMMON_ERROR_RESPONSES)


@router.get("", response_model=list[ProjectSummary])
def list_projects(db: Session = Depends(get_db)) -> list[ProjectSummary]:
    return project_service.list_projects(db)


@router.post("", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED)
def create_project(
    body: CreateProjectRequest, db: Session = Depends(get_db)
) -> ProjectDetail:
    return project_service.create_project(db, body)


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(project_id: int, db: Session = Depends(get_db)) -> ProjectDetail:
    return project_service.get_project_detail(db, project_id)


@router.patch("/{project_id}", response_model=ProjectDetail)
def update_project(
    project_id: int, body: UpdateProjectRequest, db: Session = Depends(get_db)
) -> ProjectDetail:
    return project_service.update_project(db, project_id, body)


@router.post(
    "/{project_id}/duplicate",
    response_model=ProjectDetail,
    status_code=status.HTTP_201_CREATED,
)
def duplicate_project(
    project_id: int,
    request: Request,
    body: DuplicateProjectRequest | None = None,
    db: Session = Depends(get_db),
) -> ProjectDetail:
    settings: Settings = request.app.state.settings
    return project_service.duplicate_project(db, settings, project_id, body)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int, request: Request, db: Session = Depends(get_db)
) -> Response:
    settings: Settings = request.app.state.settings
    project_service.delete_project(db, settings, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
