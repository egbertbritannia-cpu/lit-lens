"""Router for project dashboard overview endpoints."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import DashboardStats
from app.services import dashboard as dashboard_service

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    tags=["dashboard"],
    responses=COMMON_ERROR_RESPONSES,
)


@router.get("/dashboard", response_model=DashboardStats)
def get_project_dashboard(
    project_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> DashboardStats:
    """Return progress, pending work counts, and recent activity for a project."""
    return dashboard_service.get_dashboard_stats(db, project_id)
