"""monitoring

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29 16:53:19.270981

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "annexa_app"
TABLE = "monitoring_settings"


def upgrade() -> None:
    op.create_table(
        "monitoring_settings",
        sa.Column("system_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("favourable_outcomes", postgresql.ARRAY(sa.String(length=100)), nullable=False),
        sa.Column("last_alert_signature", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["system_id"],
            ["ai_systems.id"],
            name=op.f("fk_monitoring_settings_system_id_ai_systems"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_monitoring_settings_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("system_id", name=op.f("pk_monitoring_settings")),
    )
    op.create_index(
        op.f("ix_monitoring_settings_tenant_id"), "monitoring_settings", ["tenant_id"], unique=False
    )
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        "USING (annexa_rls_allows(tenant_id)) WITH CHECK (annexa_rls_allows(tenant_id))"
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {APP_ROLE};
            END IF;
        END
        $$
        """
    )
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_evidence_system_recorded",
            "evidence_entries",
            ["system_id", "recorded_at"],
            unique=False,
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_evidence_system_recorded",
            table_name="evidence_entries",
            postgresql_concurrently=True,
            if_exists=True,
        )
    op.drop_index(op.f("ix_monitoring_settings_tenant_id"), table_name="monitoring_settings")
    op.drop_table("monitoring_settings")
