"""supplier records and questionnaires

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29 16:15:04.771630

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "annexa_app"
TABLES = ("supplier_records", "supplier_questionnaires")


def upgrade() -> None:
    op.create_table(
        "supplier_questionnaires",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("system_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("tier", sa.String(length=40), nullable=True),
        sa.Column("recipient_email", sa.String(length=254), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("respondent", sa.Text(), nullable=False),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_supplier_questionnaires_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["system_id"],
            ["ai_systems.id"],
            name=op.f("fk_supplier_questionnaires_system_id_ai_systems"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_supplier_questionnaires_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_supplier_questionnaires")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_supplier_questionnaires_token_hash")),
    )
    op.create_index(
        op.f("ix_supplier_questionnaires_system_id"),
        "supplier_questionnaires",
        ["system_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_supplier_questionnaires_tenant_id"),
        "supplier_questionnaires",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "supplier_records",
        sa.Column("system_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_name", sa.String(length=200), nullable=False),
        sa.Column("product", sa.String(length=200), nullable=False),
        sa.Column("website", sa.String(length=500), nullable=True),
        sa.Column("contact_email", sa.String(length=254), nullable=True),
        sa.Column("contract_owner", sa.String(length=200), nullable=False),
        sa.Column("catalog_key", sa.String(length=80), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["system_id"],
            ["ai_systems.id"],
            name=op.f("fk_supplier_records_system_id_ai_systems"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_supplier_records_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_supplier_records_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("system_id", name=op.f("pk_supplier_records")),
    )
    op.create_index(
        op.f("ix_supplier_records_tenant_id"), "supplier_records", ["tenant_id"], unique=False
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (annexa_rls_allows(tenant_id)) WITH CHECK (annexa_rls_allows(tenant_id))"
        )
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE};
                END IF;
            END
            $$
            """
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_supplier_records_tenant_id"), table_name="supplier_records")
    op.drop_table("supplier_records")
    op.drop_index(
        op.f("ix_supplier_questionnaires_tenant_id"), table_name="supplier_questionnaires"
    )
    op.drop_index(
        op.f("ix_supplier_questionnaires_system_id"), table_name="supplier_questionnaires"
    )
    op.drop_table("supplier_questionnaires")
