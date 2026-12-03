"""Router for CSV, DOI list, and loose PDF import endpoints."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Annotated, Any, cast

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import get_db
from app.services.papers_compat import ensure_paper_for_link
from app.errors import AppError
from app.models import (
    ImportBatch,
    ImportRowCorrection,
    LibraryPdfVersion,
    LibraryRecord,
    Project,
    ProjectPaperLink,
    utcnow,
)
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import (
    ImportBatchResponse,
    ImportPreviewResponse,
    ImportPreviewRow,
    ImportRowResult,
    LibraryRecordDetail,
    RetryImportRequest,
)
from app.services import import_parser, import_runner
from app.services.library import get_library_record_detail
from app.services.normalize import normalize_title
from app.services.file_storage import materialize_file, save_file

router = APIRouter(prefix="/api/v1", tags=["imports"], responses=COMMON_ERROR_RESPONSES)


def _batch_to_response(batch: ImportBatch) -> ImportBatchResponse:
    return ImportBatchResponse(
        id=batch.id,
        project_id=batch.project_id,
        filename=batch.filename,
        status=batch.status,
        total_rows=batch.total_rows,
        processed_rows=batch.processed_rows,
        new_records=batch.new_records,
        matched_records=batch.matched_records,
        duplicate_suspects=batch.duplicate_suspects,
        errors=batch.errors,
        error_details=list(batch.error_details or []),
        column_mapping=dict(batch.column_mapping or {}),
        succeeded_rows=list(batch.succeeded_rows or []),
        add_to_project=batch.add_to_project,
        enrich=batch.enrich,
        created_at=batch.created_at,
        started_at=batch.started_at,
        finished_at=batch.finished_at,
    )


def _ensure_project(db: Session, project_id: int) -> Project:
    proj = db.get(Project, project_id)
    if proj is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")
    return proj


def _validate_tabular_filename(filename: str | None) -> str:
    if not filename:
        raise AppError(400, "INVALID_FILE_TYPE", "Thiếu tên file tải lên.")
    lower = filename.lower()
    if not (lower.endswith(".csv") or lower.endswith(".txt")):
        raise AppError(
            400,
            "INVALID_FILE_TYPE",
            "Chỉ hỗ trợ file .csv hoặc danh sách DOI .txt.",
        )
    return filename


def _parse_column_mapping_json(raw: str | None) -> dict[str, str] | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise AppError(422, "INVALID_COLUMN_MAPPING", f"column_mapping không hợp lệ: {exc}") from exc
    if not isinstance(parsed, dict):
        raise AppError(422, "INVALID_COLUMN_MAPPING", "column_mapping phải là JSON object.")
    return {str(k): str(v) for k, v in parsed.items()}


def _persist_batch_file(settings: Settings, batch_id: int, content: bytes, filename: str) -> str:
    imports_dir = settings.data_dir / "imports"
    imports_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".txt" if filename.lower().endswith(".txt") else ".csv"
    dest = imports_dir / f"{batch_id}{suffix}"
    return save_file(settings, content, dest, "text/plain" if suffix == ".txt" else "text/csv")


@router.post("/projects/{project_id}/imports/preview", response_model=ImportPreviewResponse)
async def preview_import_file(
    project_id: int,
    file: Annotated[UploadFile, File(description="CSV or DOI-list file to preview")],
    db: Annotated[Session, Depends(get_db)],
    column_mapping: Annotated[str | None, Form()] = None,
) -> ImportPreviewResponse:
    """Read-only preview of CSV or DOI-list import."""
    _ensure_project(db, project_id)
    filename = _validate_tabular_filename(file.filename)
    explicit_mapping = _parse_column_mapping_json(column_mapping)

    content = await file.read()
    suffix = ".txt" if filename.lower().endswith(".txt") else ".csv"
    with tempfile.NamedTemporaryFile(mode="wb", delete=False, suffix=suffix) as tmp_file:
        tmp_file.write(content)
        tmp_path = Path(tmp_file.name)

    try:
        preview = import_parser.preview_import(db, tmp_path, column_mapping=explicit_mapping)
        return ImportPreviewResponse(
            detected_headers=preview.detected_headers,
            suggested_mapping=preview.suggested_mapping,
            total_rows=preview.total_rows,
            new_records=preview.new_records,
            matched_records=preview.matched_records,
            duplicate_suspects=preview.duplicate_suspects,
            errors=preview.errors,
            error_rows=preview.error_rows,
            preview_rows=[ImportPreviewRow(**row) for row in preview.preview_rows],
        )
    finally:
        tmp_path.unlink(missing_ok=True)


@router.post("/projects/{project_id}/imports/upload", response_model=ImportBatchResponse)
async def upload_import_file(
    project_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File(description="CSV or DOI-list file to import")],
    db: Annotated[Session, Depends(get_db)],
    column_mapping: Annotated[str | None, Form()] = None,
    run_in_background: Annotated[bool, Form()] = False,
    enrich: Annotated[bool, Form()] = False,
    add_to_project: Annotated[bool, Form()] = True,
) -> ImportBatchResponse:
    """Upload a CSV/DOI-list file for import (synchronous by default or background)."""
    _ensure_project(db, project_id)
    filename = _validate_tabular_filename(file.filename)
    explicit_mapping = _parse_column_mapping_json(column_mapping)

    content = await file.read()
    settings: Settings = request.app.state.settings
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    http_client: httpx.AsyncClient | None = getattr(request.app.state, "import_http_client", None)

    # Probe headers/mapping via temp file before committing batch
    suffix = ".txt" if filename.lower().endswith(".txt") else ".csv"
    with tempfile.NamedTemporaryFile(mode="wb", delete=False, suffix=suffix) as tmp_file:
        tmp_file.write(content)
        tmp_path = Path(tmp_file.name)

    try:
        rows, headers, parse_errors = import_parser.parse_csv(tmp_path)
        if parse_errors:
            raise AppError(400, "INVALID_CSV", f"Không thể đọc file CSV: {parse_errors[0]}")
        resolved_mapping = explicit_mapping if explicit_mapping is not None else import_parser.map_columns(headers)
        preview = import_parser.preview_import(db, tmp_path, column_mapping=resolved_mapping)
    finally:
        tmp_path.unlink(missing_ok=True)

    batch = ImportBatch(
        project_id=project_id,
        filename=filename[:255],
        status="queued",
        total_rows=len(rows),
        duplicate_suspects=preview.duplicate_suspects,
        column_mapping=resolved_mapping,
        add_to_project=add_to_project,
        enrich=enrich,
    )
    db.add(batch)
    db.flush()

    persisted_path = _persist_batch_file(settings, batch.id, content, filename)
    batch.source_file_path = str(persisted_path)
    db.commit()
    db.refresh(batch)

    if run_in_background:
        background_tasks.add_task(
            import_runner.execute_import_batch,
            batch.id,
            session_factory,
            settings,
            None,
            http_client,
        )
        return _batch_to_response(batch)

    await import_runner.execute_import_batch(
        batch.id,
        session_factory,
        settings,
        client=http_client,
    )
    db.expire_all()
    refreshed = db.get(ImportBatch, batch.id)
    assert refreshed is not None
    return _batch_to_response(refreshed)


@router.post(
    "/projects/{project_id}/imports/confirm",
    response_model=ImportBatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def confirm_import_file(
    project_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File(description="CSV or DOI-list file to confirm")],
    db: Annotated[Session, Depends(get_db)],
    column_mapping: Annotated[str | None, Form()] = None,
    add_to_project: Annotated[bool, Form()] = True,
    enrich: Annotated[bool, Form()] = True,
) -> ImportBatchResponse:
    """Confirm CSV/DOI-list import and enqueue background execution (202 Accepted)."""
    _ensure_project(db, project_id)
    filename = _validate_tabular_filename(file.filename)
    explicit_mapping = _parse_column_mapping_json(column_mapping)

    content = await file.read()
    settings: Settings = request.app.state.settings
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    http_client: httpx.AsyncClient | None = getattr(request.app.state, "import_http_client", None)

    suffix = ".txt" if filename.lower().endswith(".txt") else ".csv"
    with tempfile.NamedTemporaryFile(mode="wb", delete=False, suffix=suffix) as tmp_file:
        tmp_file.write(content)
        tmp_path = Path(tmp_file.name)

    try:
        rows, headers, parse_errors = import_parser.parse_csv(tmp_path)
        if parse_errors:
            raise AppError(400, "INVALID_CSV", f"Không thể đọc file CSV: {parse_errors[0]}")
        resolved_mapping = explicit_mapping if explicit_mapping is not None else import_parser.map_columns(headers)
        preview = import_parser.preview_import(db, tmp_path, column_mapping=resolved_mapping)
    finally:
        tmp_path.unlink(missing_ok=True)

    batch = ImportBatch(
        project_id=project_id,
        filename=filename[:255],
        status="queued",
        total_rows=len(rows),
        duplicate_suspects=preview.duplicate_suspects,
        column_mapping=resolved_mapping,
        add_to_project=add_to_project,
        enrich=enrich,
    )
    db.add(batch)
    db.flush()

    persisted_path = _persist_batch_file(settings, batch.id, content, filename)
    batch.source_file_path = str(persisted_path)
    db.commit()
    db.refresh(batch)

    background_tasks.add_task(
        import_runner.execute_import_batch,
        batch.id,
        session_factory,
        settings,
        None,
        http_client,
    )
    return _batch_to_response(batch)


@router.get("/projects/{project_id}/imports", response_model=list[ImportBatchResponse])
def list_project_imports(
    project_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> list[ImportBatchResponse]:
    """List all import batches for a project."""
    _ensure_project(db, project_id)
    batches = (
        db.execute(
            select(ImportBatch)
            .where(ImportBatch.project_id == project_id)
            .order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
        )
        .scalars()
        .all()
    )
    return [_batch_to_response(b) for b in batches]


@router.get("/imports/{batch_id}", response_model=ImportBatchResponse)
def get_import_batch(
    batch_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> ImportBatchResponse:
    """Get import batch details."""
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise AppError(404, "IMPORT_BATCH_NOT_FOUND", f"Không tìm thấy đợt nhập #{batch_id}.")
    return _batch_to_response(batch)


@router.get("/imports/{batch_id}/rows", response_model=list[ImportRowResult])
def get_import_rows(
    batch_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> list[ImportRowResult]:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise AppError(404, "IMPORT_BATCH_NOT_FOUND", f"Không tìm thấy đợt nhập #{batch_id}.")
    if not batch.source_file_path:
        raise AppError(404, "IMPORT_SOURCE_MISSING", "Không tìm thấy file gốc.")
    with materialize_file(batch.source_file_path, request.app.state.settings, suffix=Path(batch.filename).suffix) as path:
        rows, _, parse_errors = import_parser.parse_csv(path, source_filename=batch.filename)
    if parse_errors:
        raise AppError(422, "INVALID_CSV", parse_errors[0])
    records = db.execute(select(LibraryRecord)).scalars().all()
    indexed: dict[int, tuple[LibraryRecord, dict[str, Any]]] = {}
    for record in records:
        for entry in (record.metadata_sources or {}).get("import_rows", []):
            if isinstance(entry, dict) and entry.get("batch_id") == batch_id and isinstance(entry.get("row"), int):
                indexed[entry["row"]] = (record, entry)
    errors = {int(entry["row"]): str(entry.get("error", "")) for entry in batch.error_details
              if isinstance(entry.get("row"), int) and entry["row"] > 0}
    succeeded = set(batch.succeeded_rows or [])
    corrections = {item.row_number: item.values for item in db.execute(
        select(ImportRowCorrection).where(ImportRowCorrection.batch_id == batch_id)
    ).scalars().all()}
    results = []
    for row_number, row in enumerate(rows, start=1):
        match = indexed.get(row_number)
        status = "error" if row_number in errors else (
            match[1].get("status", "processed") if match else
            ("processed" if row_number in succeeded else "pending")
        )
        results.append(ImportRowResult(
            row=row_number, status=status, library_record_id=match[0].id if match else None,
            title=match[0].title if match else None, error=errors.get(row_number),
            values={key: import_parser.unescape_formula(str(value)) for key, value in row.items()},
            corrections=match[1].get("corrections", {}) if match else corrections.get(row_number, {}),
        ))
    return results


@router.post("/imports/{batch_id}/retry", response_model=ImportBatchResponse)
async def retry_import_batch(
    batch_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
    body: RetryImportRequest | None = None,
    run_in_background: bool = Query(False),
) -> ImportBatchResponse:
    """Retry failed rows of an import batch idempotently, skipping `succeeded_rows`."""
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise AppError(404, "IMPORT_BATCH_NOT_FOUND", f"Không tìm thấy đợt nhập #{batch_id}.")

    if not batch.source_file_path:
        raise AppError(
            404,
            "IMPORT_SOURCE_MISSING",
            "Không tìm thấy file CSV gốc trên đĩa để chạy lại.",
        )

    with materialize_file(batch.source_file_path, request.app.state.settings):
        pass

    values: dict[str, Any] = {
        "errors": 0, "error_details": [], "status": "queued",
        "processed_rows": len(set(batch.succeeded_rows or [])), "finished_at": None,
    }
    if body and body.column_mapping is not None:
        values["column_mapping"] = dict(body.column_mapping)
    requested_corrections = body.row_overrides if body else {}
    if any(row < 1 or row > batch.total_rows for row in requested_corrections):
        raise AppError(422, "INVALID_IMPORT_ROW", "Số dòng chỉnh sửa không nằm trong lượt nhập.")
    claimed = db.execute(
        update(ImportBatch).where(
            ImportBatch.id == batch_id,
            ImportBatch.status.not_in(["queued", "running"]),
        ).values(**values)
    )
    if cast(CursorResult[Any], claimed).rowcount != 1:
        raise AppError(409, "IMPORT_RUNNING", "Lượt nhập đang chạy.")
    succeeded = set(batch.succeeded_rows or [])
    for row, correction in requested_corrections.items():
        if row in succeeded:
            continue
        saved = db.get(ImportRowCorrection, (batch_id, row))
        if saved is None:
            db.add(ImportRowCorrection(batch_id=batch_id, row_number=row, values=dict(correction)))
        else:
            saved.values = {**saved.values, **correction}
    db.commit()

    settings: Settings = request.app.state.settings
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    http_client: httpx.AsyncClient | None = getattr(request.app.state, "import_http_client", None)

    row_overrides: dict[int, dict[str, Any]] | None = body.row_overrides if body else None
    if run_in_background:
        db.expire_all()
        refreshed = db.get(ImportBatch, batch.id)
        assert refreshed is not None
        background_tasks.add_task(import_runner.execute_import_batch, batch.id, session_factory,
                                  settings, row_overrides, http_client)
        return _batch_to_response(refreshed)
    await import_runner.execute_import_batch(
        batch.id,
        session_factory,
        settings,
        row_overrides=row_overrides,
        client=http_client,
    )
    db.expire_all()
    refreshed = db.get(ImportBatch, batch.id)
    assert refreshed is not None
    return _batch_to_response(refreshed)


@router.post("/projects/{project_id}/imports/pdf", response_model=LibraryRecordDetail)
async def upload_loose_pdf(
    project_id: int,
    request: Request,
    file: Annotated[UploadFile, File(description="Loose PDF file to import")],
    db: Annotated[Session, Depends(get_db)],
    target_record_id: int | None = Query(None, description="Optional existing LibraryRecord ID"),
    add_to_project: bool = Query(True, description="Attach the PDF to the current project"),
) -> LibraryRecordDetail:
    """Upload a loose PDF, create placeholder or attach to existing record, and link to project."""
    project = _ensure_project(db, project_id)
    settings: Settings = request.app.state.settings

    content = await file.read()
    if not content:
        raise AppError(422, "EMPTY_PDF", "File PDF rỗng.")
    max_bytes = settings.max_pdf_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise AppError(
            422,
            "PDF_TOO_LARGE",
            f"File PDF vượt quá giới hạn {settings.max_pdf_size_mb} MB.",
        )
    if not content.startswith(b"%PDF-"):
        raise AppError(
            422,
            "INVALID_PDF",
            "File tải lên không đúng định dạng PDF (%PDF- header không hợp lệ).",
        )

    original_name = file.filename or "untitled.pdf"
    if target_record_id is not None:
        record = db.get(LibraryRecord, target_record_id)
        if record is None:
            raise AppError(
                404,
                "LIBRARY_RECORD_NOT_FOUND",
                f"Không tìm thấy bản ghi thư viện #{target_record_id}.",
            )
    else:
        stem = Path(original_name).stem.replace("_", " ").replace("-", " ").strip()
        placeholder_title = stem or "Untitled PDF"
        record = LibraryRecord(
            title=placeholder_title,
            title_norm=normalize_title(placeholder_title) or "untitled pdf",
            metadata_sources={"loose_pdf": True, "original_filename": original_name},
        )
        db.add(record)
        db.flush()

    existing_link = db.execute(
        select(ProjectPaperLink).where(
            ProjectPaperLink.project_id == project.id,
            ProjectPaperLink.library_record_id == record.id,
        )
    ).scalar_one_or_none()
    if add_to_project and existing_link is not None and existing_link.deleted_at is not None:
        raise AppError(409, "RESTORE_REQUIRED", "Bài đã được gỡ khỏi dự án. Hãy khôi phục trước khi gắn PDF.")

    file_hash = hashlib.sha256(content).hexdigest()
    existing_versions = (
        db.execute(
            select(LibraryPdfVersion).where(
                LibraryPdfVersion.library_record_id == record.id
            )
        )
        .scalars()
        .all()
    )
    matching_version = next(
        (v for v in existing_versions if v.file_hash == file_hash), None
    )

    if matching_version is None:
        next_version = max((v.version for v in existing_versions), default=0) + 1
        pdf_dir = settings.data_dir / "library" / "pdfs"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        dest = pdf_dir / f"{record.id}_v{next_version}.pdf"
        reference = save_file(settings, content, dest, "application/pdf")

        matching_version = LibraryPdfVersion(
            library_record_id=record.id,
            version=next_version,
            file_path=reference,
            file_hash=file_hash,
            file_size_bytes=len(content),
            source_description=f"Loose PDF upload: {original_name}",
        )
        db.add(matching_version)
        db.flush()

    if not add_to_project:
        db.commit()
        return get_library_record_detail(db, record.id)

    now = utcnow()
    if existing_link is None:
        link = ProjectPaperLink(
            project_id=project.id,
            library_record_id=record.id,
            screening_status="pending",
            pdf_version_id=matching_version.id,
            source_origin="import",
            provenance_json=[{"origin": "import", "loose_pdf": original_name, "added_at": now.isoformat()}],
        )
        db.add(link)
        db.flush()
    else:
        existing_link.pdf_version_id = matching_version.id
        prov = list(existing_link.provenance_json or [])
        prov.append({"origin": "import", "loose_pdf": original_name, "updated_at": now.isoformat()})
        existing_link.provenance_json = prov
        link = existing_link

    paper = ensure_paper_for_link(db, link, record)
    paper.pdf_path = matching_version.file_path
    if paper.status == "metadata_only":
        paper.status = "manual_uploaded"

    project.updated_at = now
    db.commit()
    return get_library_record_detail(db, record.id)
