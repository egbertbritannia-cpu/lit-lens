from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

DEFAULT_EXTRACTION_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "doi",
        "label": "DOI",
        "type": "string",
        "required": True,
        "description": "DOI chuẩn của bài báo",
    },
    {
        "key": "research_objective",
        "label": "Mục tiêu nghiên cứu",
        "type": "string",
        "required": True,
        "description": "Mục tiêu nghiên cứu chính",
    },
    {
        "key": "methodology",
        "label": "Phương pháp",
        "type": "string",
        "required": True,
        "description": "Phương pháp / Mô hình sử dụng",
    },
    {
        "key": "dataset",
        "label": "Bộ dữ liệu",
        "type": "string",
        "required": True,
        "description": "Bộ dữ liệu & kích thước mẫu",
    },
    {
        "key": "key_findings",
        "label": "Kết quả chính",
        "type": "string[]",
        "required": True,
        "description": "Danh sách kết quả chính",
    },
    {
        "key": "limitations",
        "label": "Hạn chế",
        "type": "string",
        "required": True,
        "description": "Hạn chế tác giả tự nêu",
    },
    {
        "key": "future_work",
        "label": "Hướng phát triển",
        "type": "string",
        "required": True,
        "description": "Hướng phát triển đề xuất",
    },
]


def default_extraction_schema_copy() -> list[dict[str, Any]]:
    return [dict(item) for item in DEFAULT_EXTRACTION_SCHEMA]


def compute_schema_hash(schema_fields: list[dict[str, Any]]) -> str:
    canonical = json.dumps(schema_fields, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def utcnow() -> datetime:
    return datetime.now(UTC)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    research_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    inclusion_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    exclusion_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_schema: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=default_extraction_schema_copy
    )
    extraction_schema_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=lambda: compute_schema_hash(DEFAULT_EXTRACTION_SCHEMA),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    search_runs: Mapped[list[SearchRun]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    papers: Mapped[list[Paper]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    module_jobs: Mapped[list[ModuleJob]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class SearchRun(Base):
    __tablename__ = "search_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    keyword: Mapped[str] = mapped_column(String(200), nullable=False)
    boolean_query: Mapped[str] = mapped_column(Text, nullable=False)
    run_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    sources: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    year_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    year_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_citations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    only_open_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dedup_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_results: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    n_identified_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_by_source: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    n_duplicates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_existing_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_filtered_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_errors: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)
    api_versions: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    project: Mapped[Project] = relationship(back_populates="search_runs")


class Paper(Base):
    __tablename__ = "papers"
    __table_args__ = (UniqueConstraint("project_id", "doi", name="uq_papers_project_doi"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    title_norm: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    authors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    venue: Mapped[str | None] = mapped_column(Text, nullable=True)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    citations: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    is_open_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    oa_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    screening_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )
    screening_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="metadata_only", index=True
    )
    possible_duplicate_of: Mapped[int | None] = mapped_column(
        ForeignKey("papers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    duplicate_similarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    pdf_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    markdown_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    extraction_schema_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extraction_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    truncated_for_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_runs.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    project: Mapped[Project] = relationship(back_populates="papers")
    sources: Mapped[list[PaperSource]] = relationship(
        back_populates="paper", cascade="all, delete-orphan"
    )


class PaperSource(Base):
    __tablename__ = "paper_sources"
    __table_args__ = (
        UniqueConstraint("paper_id", "source", "source_id", name="uq_paper_sources_identity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_id: Mapped[int] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("search_runs.id", ondelete="CASCADE"), nullable=False
    )
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    paper: Mapped[Paper] = relationship(back_populates="sources")


class ModuleJob(Base):
    __tablename__ = "module_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    paper_ids: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    progress_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship(back_populates="module_jobs")


class LibraryRecord(Base):
    """Centralized metadata for unique DOIs across all projects."""
    __tablename__ = "library_records"
    __table_args__ = (Index("uq_library_records_doi", "doi", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    title_norm: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    authors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    venue: Mapped[str | None] = mapped_column(Text, nullable=True)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    citations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_open_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    oa_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    alternate_dois: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    metadata_sources: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    project_links: Mapped[list[ProjectPaperLink]] = relationship(
        back_populates="library_record", cascade="all, delete-orphan"
    )
    pdf_versions: Mapped[list[LibraryPdfVersion]] = relationship(
        back_populates="library_record", cascade="all, delete-orphan"
    )


class ProjectPaperLink(Base):
    """Many-to-many link between projects and library records with project-specific data."""
    __tablename__ = "project_paper_links"
    __table_args__ = (
        UniqueConstraint("project_id", "library_record_id", name="uq_project_library_record"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    library_record_id: Mapped[int] = mapped_column(
        ForeignKey("library_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    screening_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )
    screening_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    extraction_schema_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extraction_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("library_pdf_versions.id", ondelete="SET NULL"), nullable=True
    )
    markdown_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    truncated_for_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_runs.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    source_origin: Mapped[str] = mapped_column(
        String(16), nullable=False, default="search", index=True
    )
    provenance_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    project: Mapped[Project] = relationship()
    library_record: Mapped[LibraryRecord] = relationship(back_populates="project_links")
    pdf_version: Mapped[LibraryPdfVersion | None] = relationship()


class DuplicateResolution(Base):
    """Persistent decisions for library duplicate suspect pairs."""

    __tablename__ = "duplicate_resolutions"
    __table_args__ = (
        UniqueConstraint("record_a_id", "record_b_id", name="uq_duplicate_resolution_pair"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    record_a_id: Mapped[int] = mapped_column(
        ForeignKey("library_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    record_b_id: Mapped[int] = mapped_column(
        ForeignKey("library_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="separate")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class LibraryPdfVersion(Base):
    """Versioned PDF files for library records."""
    __tablename__ = "library_pdf_versions"
    __table_args__ = (
        UniqueConstraint("library_record_id", "version", name="uq_library_pdf_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    library_record_id: Mapped[int] = mapped_column(
        ForeignKey("library_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    source_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    library_record: Mapped[LibraryRecord] = relationship(back_populates="pdf_versions")


class ImportBatch(Base):
    """Track CSV import batches for auditing and resume capability."""
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_suspects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_details: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    column_mapping: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    source_file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    succeeded_rows: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    add_to_project: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enrich: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship()


class ImportRowCorrection(Base):
    """Durable edits for a row that may need to be retried after interruption."""
    __tablename__ = "import_row_corrections"

    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"), primary_key=True)
    row_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class WorkspaceState(Base):
    """Workspace-wide selection, stored independently of browser storage."""
    __tablename__ = "workspace_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active_project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
