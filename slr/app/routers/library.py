"""Router for library endpoints."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import LibraryPdfVersion
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import (
    AddToProjectRequest,
    AddToProjectResponse,
    DismissDuplicateRequest,
    DismissDuplicateResponse,
    FindDuplicatesResponse,
    LibraryRecordDetail,
    LibrarySearchResponse,
    MergeRecordsRequest,
    MergeRecordsResponse,
    PendingDuplicatePairsResponse,
    UpdateLibraryRecordRequest,
)
from app.services import library as library_service
from app.services.file_storage import pdf_response

router = APIRouter(prefix="/api/v1", tags=["library"], responses=COMMON_ERROR_RESPONSES)


@router.get("/library/{record_id}/pdf/{version_id}")
def get_library_pdf(
    record_id: int,
    version_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> FileResponse:
    version = db.get(LibraryPdfVersion, version_id)
    if version is None or version.library_record_id != record_id:
        raise AppError(404, "PDF_NOT_FOUND", "Không tìm thấy phiên bản PDF.")
    return pdf_response(version.file_path, request.app.state.settings,
                        f"paper-{record_id}-v{version.version}.pdf")


@router.get("/library/search", response_model=LibrarySearchResponse)
def search_library(
    db: Annotated[Session, Depends(get_db)],
    q: str | None = Query(None, description="Text search query"),
    doi: str | None = Query(None, description="Exact DOI match"),
    year_from: int | None = Query(None, description="Minimum year"),
    year_to: int | None = Query(None, description="Maximum year"),
    min_citations: int | None = Query(None, description="Minimum citations"),
    project_id: int | None = Query(None, description="Filter records linked to project"),
    source_origin: Literal["library", "import", "search"] | None = Query(None, description="Filter by initial project source"),
    has_pdf: bool | None = Query(None, description="Filter records having at least one PDF"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=200, description="Items per page"),
) -> LibrarySearchResponse:
    """Search library records with filters."""
    items, total = library_service.search_library(
        db=db,
        q=q,
        doi=doi,
        year_from=year_from,
        year_to=year_to,
        min_citations=min_citations,
        project_id=project_id,
        source_origin=source_origin,
        has_pdf=has_pdf,
        page=page,
        page_size=page_size,
    )
    return LibrarySearchResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/library/duplicates/pending", response_model=PendingDuplicatePairsResponse)
def list_pending_duplicates(
    db: Annotated[Session, Depends(get_db)],
    project_id: int | None = Query(None, description="Optional project ID scope"),
    threshold: float = Query(0.75, ge=0.0, le=1.0, description="Similarity threshold"),
) -> PendingDuplicatePairsResponse:
    """List unresolved duplicate suspect pairs."""
    pairs = library_service.list_pending_duplicates(
        db=db, project_id=project_id, threshold=threshold
    )
    return PendingDuplicatePairsResponse(pairs=pairs, total=len(pairs))


@router.post("/library/duplicates/dismiss", response_model=DismissDuplicateResponse)
def dismiss_duplicate_pair(
    request: DismissDuplicateRequest,
    db: Annotated[Session, Depends(get_db)],
) -> DismissDuplicateResponse:
    """Persist decision to keep two duplicate suspects separate."""
    res = library_service.dismiss_duplicate_pair(
        db=db,
        record_a_id=request.record_a_id,
        record_b_id=request.record_b_id,
    )
    return DismissDuplicateResponse(
        record_a_id=res.record_a_id,
        record_b_id=res.record_b_id,
        decision=res.decision,
    )


@router.post("/library/merge", response_model=MergeRecordsResponse)
def merge_records(
    request: MergeRecordsRequest,
    db: Annotated[Session, Depends(get_db)],
) -> MergeRecordsResponse:
    """Merge two library records, combining metadata and updating all links."""
    merged_summary = library_service.merge_records(
        db=db,
        target_id=request.target_id,
        source_id=request.source_id,
    )
    return MergeRecordsResponse(merged_record=merged_summary)


@router.get("/library/{record_id}", response_model=LibraryRecordDetail)
def get_library_record(
    record_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> LibraryRecordDetail:
    """Get full library record detail including PDF versions and project usage."""
    return library_service.get_library_record_detail(db=db, record_id=record_id)


@router.patch("/library/{record_id}", response_model=LibraryRecordDetail)
def update_library_record(
    record_id: int,
    request: UpdateLibraryRecordRequest,
    db: Annotated[Session, Depends(get_db)],
) -> LibraryRecordDetail:
    """Update metadata fields on a library record (e.g., loose PDF placeholder)."""
    return library_service.update_library_record(db=db, record_id=record_id, body=request)


@router.post("/projects/{project_id}/library/add", response_model=AddToProjectResponse)
def add_to_project(
    project_id: int,
    request: AddToProjectRequest,
    db: Annotated[Session, Depends(get_db)],
) -> AddToProjectResponse:
    """Add library records to a project (idempotent, with soft-delete restore support)."""
    return library_service.add_to_project(
        db=db,
        project_id=project_id,
        library_record_ids=request.library_record_ids,
        restore_deleted=request.restore_deleted,
    )


@router.get("/library/{record_id}/duplicates", response_model=FindDuplicatesResponse)
def find_duplicates(
    record_id: int,
    db: Annotated[Session, Depends(get_db)],
    threshold: float = Query(0.75, ge=0.0, le=1.0, description="Similarity threshold"),
) -> FindDuplicatesResponse:
    """Find potential duplicate records based on title similarity."""
    suspects = library_service.find_duplicate_suspects(
        db=db,
        record_id=record_id,
        threshold=threshold,
    )
    return FindDuplicatesResponse(suspects=suspects, errors=[])
