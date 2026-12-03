"""Consolidate legacy DOI collisions and enforce uniqueness."""
from alembic import op
from sqlalchemy.orm import Session

from app.services.library_doi_migration import ensure_unique_library_dois

revision = "0004_unique_library_doi"
down_revision = "0003_import_row_corrections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with Session(bind=op.get_bind(), autoflush=False) as db:
        ensure_unique_library_dois(db)
        db.flush()


def downgrade() -> None:
    op.drop_index("uq_library_records_doi", table_name="library_records")
