"""regulation watch

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29 18:05:17.661538

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "annexa_app"
TABLES = ("regulation_watch_changes", "regulation_watch_snapshots")


def upgrade() -> None:
    op.create_table(
        "regulation_watch_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.String(length=60), nullable=False),
        sa.Column("source_name", sa.String(length=200), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("added", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("removed", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regulation_watch_changes")),
    )
    op.create_index(
        op.f("ix_regulation_watch_changes_detected_at"),
        "regulation_watch_changes",
        ["detected_at"],
        unique=False,
    )
    op.create_table(
        "regulation_watch_snapshots",
        sa.Column("source_key", sa.String(length=60), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("source_key", name=op.f("pk_regulation_watch_snapshots")),
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                GRANT SELECT, INSERT, UPDATE ON {", ".join(TABLES)} TO {APP_ROLE};
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("regulation_watch_snapshots")
    op.drop_index(
        op.f("ix_regulation_watch_changes_detected_at"), table_name="regulation_watch_changes"
    )
    op.drop_table("regulation_watch_changes")
