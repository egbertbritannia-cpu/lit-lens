"""Persist corrections submitted for retry across application restarts."""
from alembic import op
import sqlalchemy as sa

revision = "0003_import_row_corrections"
down_revision = "0002_add_library_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "import_row_corrections" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "import_row_corrections",
            sa.Column("batch_id", sa.Integer(), sa.ForeignKey("import_batches.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("row_number", sa.Integer(), primary_key=True),
            sa.Column("values", sa.JSON(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("import_row_corrections")
