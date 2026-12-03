from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
import secrets

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.errors import AppError
from app.models import (
    ImportBatch,
    ModuleJob,
    Project,
    SearchRun,
    compute_schema_hash,
    default_extraction_schema_copy,
    utcnow,
)
from app.routers import (
    dashboard,
    extraction,
    health,
    imports,
    library,
    papers,
    pdfs,
    projects,
    queries,
    runs,
    synthesis,
    workspace,
)
from app.schemas import ErrorResponse
from app.services.papers_compat import restore_review_papers
from app.services.library_doi_migration import ensure_unique_library_dois


def _recover_orphaned_jobs_and_bootstrap_project(session_factory: sessionmaker[Any]) -> None:
    now = utcnow()
    with session_factory() as db:
        orphaned_runs = (
            db.execute(select(SearchRun).where(SearchRun.status.in_(["queued", "running"])))
            .scalars()
            .all()
        )
        for run in orphaned_runs:
            run.status = "failed"
            run.finished_at = now
            run.error = "Server restarted while run was in progress"

        orphaned_jobs = (
            db.execute(select(ModuleJob).where(ModuleJob.status.in_(["queued", "running"])))
            .scalars()
            .all()
        )
        for job in orphaned_jobs:
            job.status = "failed"
            job.finished_at = now
            job.error = "Server restarted while job was in progress"

        orphaned_imports = (
            db.execute(select(ImportBatch).where(ImportBatch.status.in_(["queued", "running"])))
            .scalars()
            .all()
        )
        for batch in orphaned_imports:
            batch.status = "failed"
            batch.finished_at = now
            details = list(batch.error_details or [])
            details.append({"row": 0, "error": "Server restarted while import was in progress"})
            batch.error_details = details

        existing_project = db.execute(select(Project.id).limit(1)).scalar()
        if existing_project is None:
            default_schema = default_extraction_schema_copy()
            db.add(
                Project(
                    name="Dự án mặc định",
                    extraction_schema=default_schema,
                    extraction_schema_hash=compute_schema_hash(default_schema),
                )
            )
        restore_review_papers(db)
        db.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if resolved_settings.require_api_key and not resolved_settings.api_access_key:
            raise ValueError("REQUIRE_API_KEY requires API_ACCESS_KEY")
        if resolved_settings.storage_backend == "google_drive" and not all((
            resolved_settings.google_drive_client_id, resolved_settings.google_drive_client_secret,
            resolved_settings.google_drive_refresh_token, resolved_settings.google_drive_folder_id,
        )):
            raise ValueError("Google Drive storage requires OAuth credentials and folder ID")
        resolved_settings.data_dir.mkdir(parents=True, exist_ok=True)
        engine = create_db_engine(resolved_settings.database_url)
        Base.metadata.create_all(bind=engine)
        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            with Session(bind=connection, autoflush=False) as db:
                ensure_unique_library_dois(db)
                db.flush()
        session_factory = create_session_factory(engine)
        app.state.engine = engine
        app.state.session_factory = session_factory
        _recover_orphaned_jobs_and_bootstrap_project(session_factory)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title="LitLens SLR API",
        version="0.1.0",
        description="Backend API for LitLens 5-Module Systematic Literature Review Platform",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    @app.middleware("http")
    async def protect_api(request: Request, call_next: Any) -> Any:
        if resolved_settings.require_api_key and request.url.path != "/health":
            key = resolved_settings.api_access_key
            provided = request.headers.get("x-litlens-api-key", "")
            if not key or not secrets.compare_digest(provided, key):
                return JSONResponse(status_code=401, content={
                    "code": "UNAUTHORIZED", "message": "Yêu cầu đăng nhập LitLens.", "details": None,
                })
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        payload = ErrorResponse(code=exc.code, message=exc.message, details=exc.details)
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = f"HTTP_{exc.status_code}"
        message = str(exc.detail) if exc.detail else "Request failed"
        payload = ErrorResponse(code=code, message=message, details=None)
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        payload = ErrorResponse(
            code="VALIDATION_ERROR",
            message="Dữ liệu đầu vào không hợp lệ.",
            details=exc.errors(),
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        payload = ErrorResponse(
            code="INTERNAL_ERROR",
            message="Lỗi hệ thống không mong đợi.",
            details={"type": type(exc).__name__},
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    app.include_router(health.router)
    app.include_router(projects.router)
    app.include_router(queries.router)
    app.include_router(runs.router)
    app.include_router(papers.router)
    app.include_router(pdfs.router)
    app.include_router(extraction.router)
    app.include_router(synthesis.router)
    app.include_router(library.router)
    app.include_router(imports.router)
    app.include_router(dashboard.router)
    app.include_router(workspace.router)

    return app


app = create_app()
