"""Persist the active project in the workspace database."""
from alembic import op
import sqlalchemy as sa

revision = "0005_workspace_state"
down_revision = "0004_unique_library_doi"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "workspace_state" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "workspace_state",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("active_project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True),
        )


def downgrade() -> None:
    op.drop_table("workspace_state")
