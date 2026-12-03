from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import PrismaStats, SynthesisMatrixResponse
from app.services.prisma import compute_prisma_stats
from app.services.synthesis import build_synthesis_csv, build_synthesis_matrix

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    tags=["synthesis"],
    responses=COMMON_ERROR_RESPONSES,
)


@router.get("/prisma", response_model=PrismaStats)
def get_prisma_stats(project_id: int, db: Session = Depends(get_db)) -> PrismaStats:
    return compute_prisma_stats(db, project_id)


@router.get("/synthesis", response_model=SynthesisMatrixResponse)
def get_synthesis_matrix(
    project_id: int, search: str | None = None, db: Session = Depends(get_db)
) -> SynthesisMatrixResponse:
    return build_synthesis_matrix(db, project_id, search=search)


@router.get("/synthesis/export.csv")
def export_synthesis_csv(
    project_id: int, search: str | None = None, db: Session = Depends(get_db)
) -> Response:
    matrix = build_synthesis_matrix(db, project_id, search=search)
    csv_bytes = build_synthesis_csv(matrix)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="SLR_Synthesis_Matrix_{project_id}.csv"'
            )
        },
    )
