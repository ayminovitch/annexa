"""ticket channels

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29 18:10:02.269319

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


NEW_CHANNELS = ("github", "jira", "linear")


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for channel in NEW_CHANNELS:
            op.execute(f"ALTER TYPE notification_channel ADD VALUE IF NOT EXISTS '{channel}'")
    op.add_column(
        "notification_targets",
        sa.Column(
            "options", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
    )
    op.add_column(
        "notification_targets", sa.Column("credentials_encrypted", sa.Text(), nullable=True)
    )
    op.add_column(
        "outbox_messages",
        sa.Column(
            "options", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
    )
    op.add_column("outbox_messages", sa.Column("credentials_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    channels = ", ".join(f"'{c}'" for c in NEW_CHANNELS)
    op.execute(f"DELETE FROM outbox_messages WHERE channel::text IN ({channels})")
    op.execute(f"DELETE FROM notification_targets WHERE channel::text IN ({channels})")
    op.drop_column("outbox_messages", "credentials_encrypted")
    op.drop_column("outbox_messages", "options")
    op.drop_column("notification_targets", "credentials_encrypted")
    op.drop_column("notification_targets", "options")
