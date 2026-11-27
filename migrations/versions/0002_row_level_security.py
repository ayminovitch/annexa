"""row level security and append-only evidence

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27 12:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = (
    "users",
    "api_keys",
    "ai_systems",
    "assessments",
    "evidence_entries",
    "outbox_messages",
    "notification_targets",
    "drift_baselines",
    "webhook_deliveries",
)

APP_ROLE = "annexa_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION annexa_rls_allows(row_tenant uuid) RETURNS boolean
        LANGUAGE sql STABLE AS $$
            SELECT current_setting('app.rls_bypass', true) = 'on'
                OR row_tenant = NULLIF(current_setting('app.current_tenant', true), '')::uuid
        $$
        """
    )
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (annexa_rls_allows(tenant_id)) WITH CHECK (annexa_rls_allows(tenant_id))"
        )
    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenants FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON tenants "
        "USING (annexa_rls_allows(id)) WITH CHECK (annexa_rls_allows(id))"
    )

    op.execute(
        """
        CREATE FUNCTION annexa_evidence_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE'
               AND current_setting('app.allow_evidence_purge', true) = 'on' THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'evidence_entries is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER evidence_entries_append_only BEFORE UPDATE OR DELETE "
        "ON evidence_entries FOR EACH ROW EXECUTE FUNCTION annexa_evidence_append_only()"
    )

    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                GRANT USAGE ON SCHEMA public TO {APP_ROLE};
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE};
                REVOKE UPDATE, DELETE ON evidence_entries FROM {APP_ROLE};
                GRANT EXECUTE ON FUNCTION annexa_rls_allows(uuid) TO {APP_ROLE};
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS evidence_entries_append_only ON evidence_entries")
    op.execute("DROP FUNCTION IF EXISTS annexa_evidence_append_only()")
    for table in (*TENANT_TABLES, "tenants"):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS annexa_rls_allows(uuid)")
