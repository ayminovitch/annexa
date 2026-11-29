"""ai literacy

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29 16:43:21.420418

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "annexa_app"
TABLES = ("literacy_modules", "literacy_learners", "literacy_completions")


def upgrade() -> None:
    op.create_table(
        "literacy_learners",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("group", sa.String(length=60), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_literacy_learners_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_literacy_learners")),
        sa.UniqueConstraint("tenant_id", "email", name=op.f("uq_literacy_learners_tenant_id")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_literacy_learners_token_hash")),
    )
    op.create_index(
        op.f("ix_literacy_learners_tenant_id"), "literacy_learners", ["tenant_id"], unique=False
    )
    op.create_table(
        "literacy_modules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("groups", postgresql.ARRAY(sa.String(length=60)), nullable=False),
        sa.Column("renewal_months", sa.Integer(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_literacy_modules_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_literacy_modules_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_literacy_modules")),
    )
    op.create_index(
        op.f("ix_literacy_modules_tenant_id"), "literacy_modules", ["tenant_id"], unique=False
    )
    op.create_table(
        "literacy_completions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("learner_id", sa.Uuid(), nullable=False),
        sa.Column("module_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("recorded_by", sa.Uuid(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.ForeignKeyConstraint(
            ["learner_id"],
            ["literacy_learners.id"],
            name=op.f("fk_literacy_completions_learner_id_literacy_learners"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["module_id"],
            ["literacy_modules.id"],
            name=op.f("fk_literacy_completions_module_id_literacy_modules"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"],
            ["users.id"],
            name=op.f("fk_literacy_completions_recorded_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_literacy_completions_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_literacy_completions")),
    )
    op.create_index(
        op.f("ix_literacy_completions_learner_id"),
        "literacy_completions",
        ["learner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_literacy_completions_module_id"),
        "literacy_completions",
        ["module_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_literacy_completions_tenant_id"),
        "literacy_completions",
        ["tenant_id"],
        unique=False,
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
    op.drop_index(op.f("ix_literacy_completions_tenant_id"), table_name="literacy_completions")
    op.drop_index(op.f("ix_literacy_completions_module_id"), table_name="literacy_completions")
    op.drop_index(op.f("ix_literacy_completions_learner_id"), table_name="literacy_completions")
    op.drop_table("literacy_completions")
    op.drop_index(op.f("ix_literacy_modules_tenant_id"), table_name="literacy_modules")
    op.drop_table("literacy_modules")
    op.drop_index(op.f("ix_literacy_learners_tenant_id"), table_name="literacy_learners")
    op.drop_table("literacy_learners")
