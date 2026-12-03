"""Workspace preferences shared across browser sessions."""
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Project, WorkspaceState

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


class ActiveProject(BaseModel):
    project_id: int | None = Field(default=None, gt=0)


@router.get("/active-project", response_model=ActiveProject)
def get_active_project(db: Annotated[Session, Depends(get_db)]) -> ActiveProject:
    state = db.get(WorkspaceState, 1)
    return ActiveProject(project_id=state.active_project_id if state else None)


@router.put("/active-project", response_model=ActiveProject)
def set_active_project(body: ActiveProject, db: Annotated[Session, Depends(get_db)]) -> ActiveProject:
    if body.project_id is not None and db.get(Project, body.project_id) is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{body.project_id}.")
    insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(WorkspaceState).values(id=1, active_project_id=body.project_id)
    db.execute(statement.on_conflict_do_update(index_elements=[WorkspaceState.id],
                                               set_={"active_project_id": body.project_id}))
    db.commit()
    return body
