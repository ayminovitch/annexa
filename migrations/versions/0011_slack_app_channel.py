"""slack app channel

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29 18:40:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE notification_channel ADD VALUE IF NOT EXISTS 'slack_app'")


def downgrade() -> None:
    op.execute("DELETE FROM outbox_messages WHERE channel::text = 'slack_app'")
    op.execute("DELETE FROM notification_targets WHERE channel::text = 'slack_app'")
