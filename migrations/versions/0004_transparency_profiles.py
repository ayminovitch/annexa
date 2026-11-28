"""transparency profiles

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28 10:38:59.804976

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "annexa_app"
TABLE = "transparency_profiles"


def upgrade() -> None:
    op.create_table(
        "transparency_profiles",
        sa.Column("system_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("interacts_with_people", sa.Boolean(), nullable=False),
        sa.Column("interaction_obvious", sa.Boolean(), nullable=False),
        sa.Column("obvious_rationale", sa.Text(), nullable=False),
        sa.Column("disclosed_at_first_interaction", sa.Boolean(), nullable=False),
        sa.Column("disclosure_text", sa.Text(), nullable=False),
        sa.Column("generates_synthetic_content", sa.Boolean(), nullable=False),
        sa.Column("content_types", postgresql.ARRAY(sa.String(length=10)), nullable=False),
        sa.Column("assistive_editing_only", sa.Boolean(), nullable=False),
        sa.Column("marking_method", sa.String(length=20), nullable=False),
        sa.Column("marking_detail", sa.Text(), nullable=False),
        sa.Column("emotion_or_biometric", sa.Boolean(), nullable=False),
        sa.Column("exposed_persons_informed", sa.Boolean(), nullable=False),
        sa.Column("deepfakes", sa.Boolean(), nullable=False),
        sa.Column("deepfakes_labelled", sa.Boolean(), nullable=False),
        sa.Column("artistic_work", sa.Boolean(), nullable=False),
        sa.Column("public_interest_text", sa.Boolean(), nullable=False),
        sa.Column("public_interest_labelled", sa.Boolean(), nullable=False),
        sa.Column("editorial_review", sa.Boolean(), nullable=False),
        sa.Column("accessible_format", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["system_id"],
            ["ai_systems.id"],
            name=op.f("fk_transparency_profiles_system_id_ai_systems"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_transparency_profiles_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_transparency_profiles_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("system_id", name=op.f("pk_transparency_profiles")),
    )
    op.create_index(
        op.f("ix_transparency_profiles_tenant_id"),
        "transparency_profiles",
        ["tenant_id"],
        unique=False,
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


def downgrade() -> None:
    op.drop_index(op.f("ix_transparency_profiles_tenant_id"), table_name="transparency_profiles")
    op.drop_table("transparency_profiles")
