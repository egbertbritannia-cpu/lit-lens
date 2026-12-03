from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from app.services.papers_compat import register_search_paper

from app.config import Settings
from app.errors import AppError
from app.models import Paper, Project, SearchRun, utcnow
from app.schemas import CreateRunRequest, RunDetail, RunStatus
from app.services.boolean_ast import validate_boolean_query
from app.services.dedup import upsert_candidate
from app.services.http_retry import SourceBlockedError, SourceRequestError
from app.services.interfaces import AcademicSourceClient, PageBatch, SourceSearchParams
from app.services.openalex import OpenAlexClient
from app.services.semantic_scholar import SemanticScholarClient

ClientFactory = Callable[[str, Settings], AcademicSourceClient]


def compute_run_fingerprint(project_id: int, req: CreateRunRequest) -> str:
    payload = {
        "project_id": project_id,
        "boolean_query": " ".join(req.boolean_query.split()),
        "sources": sorted(req.sources),
        "year_from": req.year_from,
        "year_to": req.year_to,
        "min_citations": req.min_citations,
        "only_open_access": req.only_open_access,
        "dedup": req.dedup,
        "max_results": req.max_results,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def run_to_detail(run: SearchRun) -> RunDetail:
    return RunDetail(
        id=run.id,
        project_id=run.project_id,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        status=cast(RunStatus, run.status),
        keyword=run.keyword,
        boolean_query=run.boolean_query,
        run_fingerprint=run.run_fingerprint,
        sources=list(run.sources),
        year_from=run.year_from,
        year_to=run.year_to,
        min_citations=run.min_citations,
        only_open_access=run.only_open_access,
        dedup_enabled=run.dedup_enabled,
        max_results=run.max_results,
        progress_json=dict(run.progress_json),
        n_identified_total=run.n_identified_total,
        n_by_source=dict(run.n_by_source),
        n_duplicates=run.n_duplicates,
        n_existing_skipped=run.n_existing_skipped,
        n_new=run.n_new,
        n_filtered_out=run.n_filtered_out,
        error=run.error,
        source_errors=dict(run.source_errors) if run.source_errors else None,
        api_versions=dict(run.api_versions) if run.api_versions else None,
    )


def create_search_run(db: Session, project_id: int, req: CreateRunRequest) -> SearchRun:
    proj = db.get(Project, project_id)
    if proj is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")

    if req.year_from is not None and req.year_to is not None and req.year_from > req.year_to:
        raise AppError(
            422,
            "INVALID_YEAR_RANGE",
            "Năm bắt đầu phải nhỏ hơn hoặc bằng năm kết thúc.",
        )

    syntax_errors = validate_boolean_query(req.boolean_query)
    if syntax_errors:
        raise AppError(
            422,
            "INVALID_BOOLEAN_QUERY",
            "Truy vấn Boolean không hợp lệ.",
            details={"errors": syntax_errors},
        )

    fingerprint = compute_run_fingerprint(project_id, req)
    active = db.execute(
        select(SearchRun).where(
            SearchRun.project_id == project_id,
            SearchRun.run_fingerprint == fingerprint,
            SearchRun.status.in_(["queued", "running"]),
        )
    ).scalar_one_or_none()
    if active is not None:
        raise AppError(
            409,
            "RUN_ALREADY_ACTIVE",
            "Truy vấn giống hệt đang chạy hoặc đang chờ trong dự án này.",
            details={"active_run_id": active.id},
        )

    initial_progress = {
        src: {"fetched": 0, "total_available": None, "status": "queued", "truncated": False}
        for src in req.sources
    }
    run = SearchRun(
        project_id=project_id,
        status="queued",
        keyword=req.keyword.strip(),
        boolean_query=req.boolean_query.strip(),
        run_fingerprint=fingerprint,
        sources=list(req.sources),
        year_from=req.year_from,
        year_to=req.year_to,
        min_citations=req.min_citations,
        only_open_access=req.only_open_access,
        dedup_enabled=req.dedup,
        max_results=req.max_results,
        progress_json=initial_progress,
        n_by_source={src: 0 for src in req.sources},
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _default_client_factory(source: str, settings: Settings) -> AcademicSourceClient:
    if source == "openalex":
        return OpenAlexClient(settings)
    if source == "semantic_scholar":
        return SemanticScholarClient(settings)
    raise ValueError(f"Unsupported source: {source}")


def _mark_run_started_sync(session_factory: sessionmaker[Session], run_id: int) -> dict[str, Any] | None:
    with session_factory() as db:
        run = db.get(SearchRun, run_id)
        if run is None:
            return None
        if run.cancel_requested:
            run.status = "cancelled"
            run.finished_at = utcnow()
            db.commit()
            return None
        run.status = "running"
        run.started_at = utcnow()
        db.commit()
        return {
            "project_id": run.project_id,
            "boolean_query": run.boolean_query,
            "sources": list(run.sources),
            "year_from": run.year_from,
            "year_to": run.year_to,
            "min_citations": run.min_citations,
            "only_open_access": run.only_open_access,
            "dedup_enabled": run.dedup_enabled,
            "max_results": run.max_results,
        }


def _is_cancel_requested_sync(session_factory: sessionmaker[Session], run_id: int) -> bool:
    with session_factory() as db:
        run = db.get(SearchRun, run_id)
        return bool(run is not None and run.cancel_requested)


def _commit_page_sync(
    session_factory: sessionmaker[Session],
    run_id: int,
    project_id: int,
    batch: PageBatch,
    dedup_enabled: bool,
    store_raw_json: bool,
) -> bool:
    with session_factory() as db:
        run = db.get(SearchRun, run_id)
        if run is None or run.cancel_requested:
            return False

        n_new = 0
        n_dups = 0
        n_existing = 0
        for cand in batch.candidates:
            res = upsert_candidate(
                db,
                project_id=project_id,
                run_id=run_id,
                candidate=cand,
                dedup_enabled=dedup_enabled,
                store_raw_json=store_raw_json,
            )
            paper = db.get(Paper, res.paper_id)
            if paper is not None:
                register_search_paper(db, paper)
            if res.action in ("inserted", "inserted_flagged"):
                n_new += 1
            elif res.action == "merged":
                n_dups += 1
            elif res.action == "existing_skipped":
                n_existing += 1

        run.n_identified_total += batch.fetched_count
        run.n_filtered_out += batch.filtered_out_count
        run.n_new += n_new
        run.n_duplicates += n_dups
        run.n_existing_skipped += n_existing

        by_source = dict(run.n_by_source)
        by_source[batch.source] = by_source.get(batch.source, 0) + batch.fetched_count
        run.n_by_source = by_source

        progress = dict(run.progress_json)
        src_prog = dict(progress.get(batch.source, {}))
        src_prog["fetched"] = src_prog.get("fetched", 0) + batch.fetched_count
        src_prog["total_available"] = batch.total_available
        src_prog["status"] = "running"
        src_prog["truncated"] = bool(src_prog.get("truncated")) or batch.truncated
        progress[batch.source] = src_prog
        run.progress_json = progress

        versions = dict(run.api_versions or {})
        versions[batch.source] = {
            "version": batch.api_version,
            "called_at": batch.called_at,
        }
        run.api_versions = versions

        db.commit()
        return True


def _mark_source_done_or_error_sync(
    session_factory: sessionmaker[Session],
    run_id: int,
    source: str,
    error_message: str | None = None,
) -> None:
    with session_factory() as db:
        run = db.get(SearchRun, run_id)
        if run is None:
            return
        progress = dict(run.progress_json)
        src_prog = dict(progress.get(source, {}))
        src_prog["status"] = "error" if error_message else "done"
        progress[source] = src_prog
        run.progress_json = progress
        if error_message:
            errs = dict(run.source_errors or {})
            errs[source] = error_message
            run.source_errors = errs
        db.commit()


def _finalize_run_sync(
    session_factory: sessionmaker[Session],
    run_id: int,
    final_status: RunStatus,
    error: str | None = None,
) -> None:
    with session_factory() as db:
        run = db.get(SearchRun, run_id)
        if run is None:
            return
        run.status = "cancelled" if run.cancel_requested else final_status
        run.finished_at = utcnow()
        if error:
            run.error = error
        db.commit()


async def execute_scrape_run(
    run_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    client_factory: ClientFactory | None = None,
) -> None:
    cfg = await asyncio.to_thread(_mark_run_started_sync, session_factory, run_id)
    if cfg is None:
        return

    factory = client_factory or _default_client_factory
    params = SourceSearchParams(
        boolean_query=cfg["boolean_query"],
        year_from=cfg["year_from"],
        year_to=cfg["year_to"],
        min_citations=cfg["min_citations"],
        only_open_access=cfg["only_open_access"],
        max_results=cfg["max_results"],
    )

    source_errors: dict[str, str] = {}
    cancelled = False

    try:
        for src in cfg["sources"]:
            if await asyncio.to_thread(_is_cancel_requested_sync, session_factory, run_id):
                cancelled = True
                break

            client = factory(src, settings)
            try:
                async for batch in client.search(params):
                    if await asyncio.to_thread(_is_cancel_requested_sync, session_factory, run_id):
                        cancelled = True
                        break
                    ok = await asyncio.to_thread(
                        _commit_page_sync,
                        session_factory,
                        run_id,
                        cfg["project_id"],
                        batch,
                        cfg["dedup_enabled"],
                        settings.store_raw_json,
                    )
                    if not ok:
                        cancelled = True
                        break
                if cancelled:
                    break
                await asyncio.to_thread(_mark_source_done_or_error_sync, session_factory, run_id, src, None)
            except (SourceBlockedError, SourceRequestError, Exception) as exc:
                msg = str(exc)
                source_errors[src] = msg
                await asyncio.to_thread(_mark_source_done_or_error_sync, session_factory, run_id, src, msg)

        if cancelled:
            await asyncio.to_thread(_finalize_run_sync, session_factory, run_id, "cancelled", None)
        elif len(source_errors) == len(cfg["sources"]):
            await asyncio.to_thread(
                _finalize_run_sync,
                session_factory,
                run_id,
                "failed",
                "; ".join(f"{k}: {v}" for k, v in source_errors.items()),
            )
        elif source_errors:
            await asyncio.to_thread(_finalize_run_sync, session_factory, run_id, "partial", None)
        else:
            await asyncio.to_thread(_finalize_run_sync, session_factory, run_id, "done", None)
    except Exception as exc:
        await asyncio.to_thread(_finalize_run_sync, session_factory, run_id, "failed", str(exc))
