"""initial full 5-module mvp schema

Revision ID: 0001_initial_full_mvp
Revises:
Create Date: 2026-12-02 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_full_mvp"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("research_question", sa.Text(), nullable=True),
        sa.Column("inclusion_criteria", sa.Text(), nullable=True),
        sa.Column("exclusion_criteria", sa.Text(), nullable=True),
        sa.Column("extraction_schema", sa.JSON(), nullable=False),
        sa.Column("extraction_schema_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "search_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("keyword", sa.String(length=200), nullable=False),
        sa.Column("boolean_query", sa.Text(), nullable=False),
        sa.Column("run_fingerprint", sa.String(length=128), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("year_from", sa.Integer(), nullable=True),
        sa.Column("year_to", sa.Integer(), nullable=True),
        sa.Column("min_citations", sa.Integer(), nullable=False),
        sa.Column("only_open_access", sa.Boolean(), nullable=False),
        sa.Column("dedup_enabled", sa.Boolean(), nullable=False),
        sa.Column("max_results", sa.Integer(), nullable=True),
        sa.Column("progress_json", sa.JSON(), nullable=False),
        sa.Column("n_identified_total", sa.Integer(), nullable=False),
        sa.Column("n_by_source", sa.JSON(), nullable=False),
        sa.Column("n_duplicates", sa.Integer(), nullable=False),
        sa.Column("n_existing_skipped", sa.Integer(), nullable=False),
        sa.Column("n_new", sa.Integer(), nullable=False),
        sa.Column("n_filtered_out", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("source_errors", sa.JSON(), nullable=True),
        sa.Column("api_versions", sa.JSON(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_search_runs_project_id", "search_runs", ["project_id"])
    op.create_index("ix_search_runs_status", "search_runs", ["status"])
    op.create_index("ix_search_runs_run_fingerprint", "search_runs", ["run_fingerprint"])

    op.create_table(
        "papers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("doi", sa.String(length=255), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("title_norm", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("venue", sa.Text(), nullable=True),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("citations", sa.Integer(), nullable=False),
        sa.Column("is_open_access", sa.Boolean(), nullable=False),
        sa.Column("oa_url", sa.Text(), nullable=True),
        sa.Column("screening_status", sa.String(length=32), nullable=False),
        sa.Column("screening_reason", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("possible_duplicate_of", sa.Integer(), nullable=True),
        sa.Column("duplicate_similarity", sa.Float(), nullable=True),
        sa.Column("pdf_path", sa.Text(), nullable=True),
        sa.Column("pdf_error", sa.Text(), nullable=True),
        sa.Column("markdown_content", sa.Text(), nullable=True),
        sa.Column("extracted_json", sa.JSON(), nullable=True),
        sa.Column("extraction_schema_hash", sa.String(length=64), nullable=True),
        sa.Column("extraction_edited", sa.Boolean(), nullable=False),
        sa.Column("extraction_error", sa.Text(), nullable=True),
        sa.Column("truncated_for_llm", sa.Boolean(), nullable=False),
        sa.Column("first_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["first_run_id"], ["search_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["possible_duplicate_of"], ["papers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "doi", name="uq_papers_project_doi"),
    )
    op.create_index("ix_papers_project_id", "papers", ["project_id"])
    op.create_index("ix_papers_title_norm", "papers", ["title_norm"])
    op.create_index("ix_papers_year", "papers", ["year"])
    op.create_index("ix_papers_citations", "papers", ["citations"])
    op.create_index("ix_papers_screening_status", "papers", ["screening_status"])
    op.create_index("ix_papers_status", "papers", ["status"])
    op.create_index("ix_papers_possible_duplicate_of", "papers", ["possible_duplicate_of"])
    op.create_index("ix_papers_deleted_at", "papers", ["deleted_at"])

    op.create_table(
        "paper_sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("raw", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["search_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("paper_id", "source", "source_id", name="uq_paper_sources_identity"),
    )
    op.create_index("ix_paper_sources_paper_id", "paper_sources", ["paper_id"])

    op.create_table(
        "module_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("job_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("paper_ids", sa.JSON(), nullable=True),
        sa.Column("progress_json", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_module_jobs_project_id", "module_jobs", ["project_id"])
    op.create_index("ix_module_jobs_status", "module_jobs", ["status"])


def downgrade() -> None:
    op.drop_table("module_jobs")
    op.drop_table("paper_sources")
    op.drop_table("papers")
    op.drop_table("search_runs")
    op.drop_table("projects")
