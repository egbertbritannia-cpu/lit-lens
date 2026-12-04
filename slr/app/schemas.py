from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Any = None


class HealthServices(BaseModel):
    storage_configured: bool = True
    gemini_configured: bool
    openalex_polite_pool: bool
    unpaywall_configured: bool
    semantic_scholar_key_configured: bool
    data_dir_writable: bool


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db_ok: bool
    services: HealthServices


# --- Module 0: Projects & Dynamic Extraction Schema ---

SchemaFieldType = Literal["string", "string[]", "number", "boolean"]


class SchemaField(BaseModel):
    key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(..., min_length=1, max_length=120)
    type: SchemaFieldType = "string"
    required: bool = True
    description: str = Field(default="", max_length=500)


class ProjectSummary(BaseModel):
    id: int
    name: str
    research_question: str | None = None
    inclusion_criteria: str | None = None
    exclusion_criteria: str | None = None
    extraction_schema_hash: str
    paper_count: int
    included_count: int
    pdf_count: int
    extracted_count: int
    pending_screening_count: int = 0
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime


class ProjectDetail(ProjectSummary):
    extraction_schema: list[SchemaField]


class DashboardStats(BaseModel):
    project_id: int
    project_name: str
    research_question: str | None = None
    inclusion_criteria: str | None = None
    exclusion_criteria: str | None = None
    extraction_schema_hash: str
    total_papers: int
    pending_screening_count: int
    included_count: int
    excluded_count: int
    screened_count: int
    pdf_count: int
    missing_pdf_count: int
    extracted_count: int
    stale_schema_count: int
    duplicate_suspects_count: int
    library_duplicate_suspects_count: int = 0
    library_sourced_count: int
    last_activity_at: datetime


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    research_question: str | None = None
    inclusion_criteria: str | None = None
    exclusion_criteria: str | None = None
    extraction_schema: list[SchemaField] | None = None


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    research_question: str | None = None
    inclusion_criteria: str | None = None
    exclusion_criteria: str | None = None
    extraction_schema: list[SchemaField] | None = None


class DuplicateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    include_papers: bool = True


# --- Module 1: Queries, Runs & Papers ---

class ExpandQueryRequest(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=200)
    language: Literal["en"] = "en"


class ExpandQueryResponse(BaseModel):
    boolean_query: str
    concept_groups: list[list[str]]
    notes: str = ""


class ValidateQueryRequest(BaseModel):
    boolean_query: str


class ValidateQueryResponse(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)


# --- Library & Project Links ---

class LibraryRecordSummary(BaseModel):
    id: int
    doi: str | None
    title: str
    year: int | None
    authors: list[str]
    venue: str | None
    citations: int
    is_open_access: bool
    created_at: datetime
    has_pdf: bool = False
    project_count: int = 0
    pdf_version_count: int = 0


class LibraryPdfVersionInfo(BaseModel):
    id: int
    version: int
    file_path: str
    file_hash: str
    file_size_bytes: int
    source_description: str | None = None
    created_at: datetime


class LibraryProjectUsage(BaseModel):
    project_id: int
    project_name: str
    screening_status: str
    screening_reason: str | None = None
    extraction_schema_hash: str | None = None
    has_extracted_json: bool = False
    pdf_version_id: int | None = None
    source_origin: str = "search"
    provenance: list[dict[str, Any]] = Field(default_factory=list)
    extracted_json: dict[str, Any] | None = None
    deleted_at: datetime | None = None
    updated_at: datetime


class LibraryRecordDetail(LibraryRecordSummary):
    abstract: str | None = None
    oa_url: str | None = None
    alternate_dois: list[str] = Field(default_factory=list)
    metadata_sources: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime
    pdf_versions: list[LibraryPdfVersionInfo] = Field(default_factory=list)
    project_links: list[LibraryProjectUsage] = Field(default_factory=list)


class UpdateLibraryRecordRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    doi: str | None = None
    year: int | None = Field(default=None, ge=1800, le=2100)
    authors: list[str] | None = None
    venue: str | None = None
    abstract: str | None = None


class LibrarySearchResponse(BaseModel):
    items: list[LibraryRecordSummary]
    total: int
    page: int
    page_size: int


class AddToProjectRequest(BaseModel):
    library_record_ids: list[int]
    restore_deleted: bool = False


class RestorableLinkInfo(BaseModel):
    library_record_id: int
    title: str
    prior_screening_status: str
    prior_screening_reason: str | None = None
    deleted_at: datetime


class AddToProjectItem(BaseModel):
    library_record_id: int
    title: str | None = None
    status: Literal["added", "already_present", "restore_required", "restored", "error"]
    message: str | None = None


class AddToProjectResponse(BaseModel):
    added_count: int
    skipped_count: int
    restored_count: int = 0
    restorable_items: list[RestorableLinkInfo] = Field(default_factory=list)
    results: list[AddToProjectItem] = Field(default_factory=list)


class MergeRecordsRequest(BaseModel):
    target_id: int
    source_id: int


class MergeRecordsResponse(BaseModel):
    merged_record: LibraryRecordSummary


class DuplicateSuspect(BaseModel):
    id: int
    doi: str | None = None
    title: str
    year: int | None = None
    authors: list[str]
    venue: str | None = None
    metadata_sources: dict[str, Any] = Field(default_factory=dict)
    similarity_score: float


class FindDuplicatesResponse(BaseModel):
    suspects: list[DuplicateSuspect]
    errors: list[str] = Field(default_factory=list)


class DismissDuplicateRequest(BaseModel):
    record_a_id: int
    record_b_id: int


class DismissDuplicateResponse(BaseModel):
    record_a_id: int
    record_b_id: int
    decision: str


class PendingDuplicateRecordSide(BaseModel):
    id: int
    doi: str | None = None
    title: str
    year: int | None = None
    authors: list[str]
    venue: str | None = None
    metadata_sources: dict[str, Any] = Field(default_factory=dict)


class PendingDuplicatePair(BaseModel):
    record_a: PendingDuplicateRecordSide
    record_b: PendingDuplicateRecordSide
    similarity_score: float


class PendingDuplicatePairsResponse(BaseModel):
    pairs: list[PendingDuplicatePair]
    total: int


# --- CSV / DOI / PDF Imports ---

class ImportPreviewRow(BaseModel):
    row: int
    title: str | None = None
    doi: str | None = None
    year: int | None = None
    status: Literal["new", "matched", "duplicate_suspect", "error"]
    error: str | None = None
    suspect_record_id: int | None = None
    suspect_row: int | None = None
    suspect_title: str | None = None
    similarity_score: float | None = None


class ImportPreviewResponse(BaseModel):
    detected_headers: list[str]
    suggested_mapping: dict[str, str]
    total_rows: int
    new_records: int
    matched_records: int
    duplicate_suspects: int
    errors: int
    error_rows: list[dict[str, Any]]
    preview_rows: list[ImportPreviewRow]


class ImportBatchResponse(BaseModel):
    id: int
    project_id: int
    filename: str
    status: str
    total_rows: int
    processed_rows: int
    new_records: int
    matched_records: int
    duplicate_suspects: int
    errors: int
    error_details: list[dict[str, Any]]
    column_mapping: dict[str, str]
    succeeded_rows: list[int] = Field(default_factory=list)
    add_to_project: bool = True
    enrich: bool = False
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RetryImportRequest(BaseModel):
    row_overrides: dict[int, dict[str, Any]] = Field(default_factory=dict)
    column_mapping: dict[str, str] | None = None


class ImportRowResult(BaseModel):
    row: int
    status: Literal["created", "matched", "processed", "error", "pending"]
    library_record_id: int | None = None
    title: str | None = None
    error: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)
    corrections: dict[str, Any] = Field(default_factory=dict)


SourceName = Literal["openalex", "semantic_scholar"]
RunStatus = Literal["queued", "running", "done", "partial", "failed", "cancelled"]
ScreeningStatus = Literal["pending", "include", "exclude"]
PaperStatus = Literal[
    "metadata_only",
    "oa_downloaded",
    "manual_needed",
    "manual_uploaded",
    "ocr_needed",
    "extracted",
]


class CreateRunRequest(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=200)
    boolean_query: str = Field(..., min_length=1)
    sources: list[SourceName] = Field(..., min_length=1)
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    min_citations: int = Field(default=0, ge=0)
    only_open_access: bool = False
    dedup: bool = True
    max_results: int | None = Field(default=None, ge=1, le=50000)


class CreateRunResponse(BaseModel):
    run_id: int
    status: RunStatus


class RunDetail(BaseModel):
    id: int
    project_id: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    status: RunStatus
    keyword: str
    boolean_query: str
    run_fingerprint: str
    sources: list[str]
    year_from: int | None = None
    year_to: int | None = None
    min_citations: int
    only_open_access: bool
    dedup_enabled: bool
    max_results: int | None = None
    progress_json: dict[str, Any]
    n_identified_total: int
    n_by_source: dict[str, int]
    n_duplicates: int
    n_existing_skipped: int
    n_new: int
    n_filtered_out: int
    error: str | None = None
    source_errors: dict[str, str] | None = None
    api_versions: dict[str, Any] | None = None


class PaperSourceInfo(BaseModel):
    source: str
    source_id: str
    run_id: int


class PaperSummary(BaseModel):
    id: int
    project_id: int
    doi: str | None = None
    title: str
    year: int | None = None
    authors: list[str]
    venue: str | None = None
    abstract: str | None = None
    citations: int
    is_open_access: bool
    oa_url: str | None = None
    screening_status: ScreeningStatus
    screening_reason: str | None = None
    status: PaperStatus
    possible_duplicate_of: int | None = None
    duplicate_similarity: float | None = None
    pdf_path: str | None = None
    pdf_error: str | None = None
    extraction_schema_hash: str | None = None
    extraction_edited: bool
    extraction_error: str | None = None
    truncated_for_llm: bool
    sources: list[str]
    created_at: datetime
    updated_at: datetime


class PaperDetail(PaperSummary):
    markdown_content: str | None = None
    extracted_json: dict[str, Any] | None = None
    source_records: list[PaperSourceInfo]


class PaginatedPapersResponse(BaseModel):
    items: list[PaperSummary]
    total: int
    page: int
    page_size: int
    total_pages: int
    included_count: int
    excluded_count: int
    pending_count: int
    pdf_count: int
    extracted_count: int


class ScreeningUpdateRequest(BaseModel):
    screening_status: ScreeningStatus
    screening_reason: str | None = Field(default=None, max_length=500)


class BulkScreeningRequest(BaseModel):
    paper_ids: list[int] = Field(..., min_length=1)
    screening_status: ScreeningStatus
    screening_reason: str | None = Field(default=None, max_length=500)


class BulkScreeningResponse(BaseModel):
    updated_count: int


# --- Module 2 & 3: Jobs, PDFs & Extraction ---

class StartJobRequest(BaseModel):
    paper_ids: list[int] | None = None


class ModuleJobDetail(BaseModel):
    id: int
    project_id: int
    job_type: Literal["pdf_download", "extraction"]
    status: RunStatus
    paper_ids: list[int] | None = None
    progress_json: dict[str, Any]
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class UpdateExtractionRequest(BaseModel):
    extracted_json: dict[str, Any]


# --- Module 4: PRISMA 2020 & Dynamic Synthesis ---

class PrismaIdentification(BaseModel):
    total_records_identified: int
    records_by_source: dict[str, int]
    duplicates_removed: int
    existing_skipped: int
    unique_records_screened: int


class PrismaScreening(BaseModel):
    pending: int
    excluded: int
    included: int
    excluded_by_reason: dict[str, int]


class PrismaRetrieval(BaseModel):
    sought_for_retrieval: int
    retrieved: int
    not_retrieved: int


class PrismaExtraction(BaseModel):
    extracted: int
    ocr_needed: int
    pending_extraction: int


class PrismaStats(BaseModel):
    project_id: int
    identification: PrismaIdentification
    screening: PrismaScreening
    retrieval: PrismaRetrieval
    extraction: PrismaExtraction


class SynthesisRow(BaseModel):
    paper_id: int
    doi: str | None = None
    title: str
    year: int | None = None
    authors: list[str]
    extraction_schema_hash: str | None = None
    schema_stale: bool
    extracted_json: dict[str, Any]


class SynthesisMatrixResponse(BaseModel):
    project_id: int
    extraction_schema_hash: str
    columns: list[SchemaField]
    rows: list[SynthesisRow]
