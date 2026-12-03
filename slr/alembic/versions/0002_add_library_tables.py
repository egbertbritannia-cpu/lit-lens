"""Add library tables for project library feature

Revision ID: 0002_add_library_tables
Revises: 0001_initial_full_mvp
Create Date: 2026-12-02 12:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_add_library_tables"
down_revision = "0001_initial_full_mvp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create library_records table
    op.create_table(
        'library_records',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('doi', sa.String(length=255), nullable=True),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('title_norm', sa.Text(), nullable=False),
        sa.Column('year', sa.Integer(), nullable=True),
        sa.Column('authors', sa.JSON(), nullable=False),
        sa.Column('venue', sa.Text(), nullable=True),
        sa.Column('abstract', sa.Text(), nullable=True),
        sa.Column('citations', sa.Integer(), nullable=False),
        sa.Column('is_open_access', sa.Boolean(), nullable=False),
        sa.Column('oa_url', sa.Text(), nullable=True),
        sa.Column('alternate_dois', sa.JSON(), nullable=False),
        sa.Column('metadata_sources', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_library_records_doi'), 'library_records', ['doi'], unique=False)
    op.create_index(op.f('ix_library_records_title_norm'), 'library_records', ['title_norm'], unique=False)
    op.create_index(op.f('ix_library_records_year'), 'library_records', ['year'], unique=False)

    # Create library_pdf_versions table
    op.create_table(
        'library_pdf_versions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('library_record_id', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('file_path', sa.Text(), nullable=False),
        sa.Column('file_hash', sa.String(length=64), nullable=False),
        sa.Column('file_size_bytes', sa.Integer(), nullable=False),
        sa.Column('source_description', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['library_record_id'], ['library_records.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('library_record_id', 'version', name='uq_library_pdf_version')
    )
    op.create_index(op.f('ix_library_pdf_versions_library_record_id'), 'library_pdf_versions', ['library_record_id'], unique=False)

    # Create project_paper_links table
    op.create_table(
        'project_paper_links',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('library_record_id', sa.Integer(), nullable=False),
        sa.Column('screening_status', sa.String(length=32), nullable=False),
        sa.Column('screening_reason', sa.Text(), nullable=True),
        sa.Column('extracted_json', sa.JSON(), nullable=True),
        sa.Column('extraction_schema_hash', sa.String(length=64), nullable=True),
        sa.Column('extraction_edited', sa.Boolean(), nullable=False),
        sa.Column('extraction_error', sa.Text(), nullable=True),
        sa.Column('pdf_version_id', sa.Integer(), nullable=True),
        sa.Column('markdown_content', sa.Text(), nullable=True),
        sa.Column('truncated_for_llm', sa.Boolean(), nullable=False),
        sa.Column('first_run_id', sa.Integer(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('source_origin', sa.String(length=16), nullable=False),
        sa.Column('provenance_json', sa.JSON(), nullable=False),
        sa.Column('added_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['library_record_id'], ['library_records.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['pdf_version_id'], ['library_pdf_versions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['first_run_id'], ['search_runs.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'library_record_id', name='uq_project_library_record')
    )
    op.create_index(op.f('ix_project_paper_links_project_id'), 'project_paper_links', ['project_id'], unique=False)
    op.create_index(op.f('ix_project_paper_links_library_record_id'), 'project_paper_links', ['library_record_id'], unique=False)
    op.create_index(op.f('ix_project_paper_links_screening_status'), 'project_paper_links', ['screening_status'], unique=False)
    op.create_index(op.f('ix_project_paper_links_deleted_at'), 'project_paper_links', ['deleted_at'], unique=False)
    op.create_index(op.f('ix_project_paper_links_source_origin'), 'project_paper_links', ['source_origin'], unique=False)

    # Create duplicate_resolutions table
    op.create_table(
        'duplicate_resolutions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('record_a_id', sa.Integer(), nullable=False),
        sa.Column('record_b_id', sa.Integer(), nullable=False),
        sa.Column('decision', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['record_a_id'], ['library_records.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['record_b_id'], ['library_records.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('record_a_id', 'record_b_id', name='uq_duplicate_resolution_pair')
    )
    op.create_index(op.f('ix_duplicate_resolutions_record_a_id'), 'duplicate_resolutions', ['record_a_id'], unique=False)
    op.create_index(op.f('ix_duplicate_resolutions_record_b_id'), 'duplicate_resolutions', ['record_b_id'], unique=False)

    # Create import_batches table
    op.create_table(
        'import_batches',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('total_rows', sa.Integer(), nullable=False),
        sa.Column('processed_rows', sa.Integer(), nullable=False),
        sa.Column('new_records', sa.Integer(), nullable=False),
        sa.Column('matched_records', sa.Integer(), nullable=False),
        sa.Column('duplicate_suspects', sa.Integer(), nullable=False),
        sa.Column('errors', sa.Integer(), nullable=False),
        sa.Column('error_details', sa.JSON(), nullable=False),
        sa.Column('column_mapping', sa.JSON(), nullable=False),
        sa.Column('source_file_path', sa.Text(), nullable=True),
        sa.Column('succeeded_rows', sa.JSON(), nullable=False),
        sa.Column('add_to_project', sa.Boolean(), nullable=False),
        sa.Column('enrich', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_import_batches_project_id'), 'import_batches', ['project_id'], unique=False)
    op.create_index(op.f('ix_import_batches_status'), 'import_batches', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_import_batches_status'), table_name='import_batches')
    op.drop_index(op.f('ix_import_batches_project_id'), table_name='import_batches')
    op.drop_table('import_batches')

    op.drop_index(op.f('ix_duplicate_resolutions_record_b_id'), table_name='duplicate_resolutions')
    op.drop_index(op.f('ix_duplicate_resolutions_record_a_id'), table_name='duplicate_resolutions')
    op.drop_table('duplicate_resolutions')
    
    op.drop_index(op.f('ix_project_paper_links_source_origin'), table_name='project_paper_links')
    op.drop_index(op.f('ix_project_paper_links_deleted_at'), table_name='project_paper_links')
    op.drop_index(op.f('ix_project_paper_links_screening_status'), table_name='project_paper_links')
    op.drop_index(op.f('ix_project_paper_links_library_record_id'), table_name='project_paper_links')
    op.drop_index(op.f('ix_project_paper_links_project_id'), table_name='project_paper_links')
    op.drop_table('project_paper_links')
    
    op.drop_index(op.f('ix_library_pdf_versions_library_record_id'), table_name='library_pdf_versions')
    op.drop_table('library_pdf_versions')
    
    op.drop_index(op.f('ix_library_records_year'), table_name='library_records')
    op.drop_index(op.f('ix_library_records_title_norm'), table_name='library_records')
    op.drop_index(op.f('ix_library_records_doi'), table_name='library_records')
    op.drop_table('library_records')
