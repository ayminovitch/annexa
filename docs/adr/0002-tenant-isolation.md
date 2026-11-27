# ADR 0002: Tenant isolation in depth

- Status: Accepted
- Date: 2026-11-27

## Context

Annexa stores one organisation's AI inventory, decisions and evidence next to another's. A single missing `WHERE tenant_id = ...` must not leak data.

## Decision

Three independent layers:

1. The tenant comes from the authenticated principal and is passed explicitly into every unit of work. There is no ambient request state.
2. Every repository adds a tenant filter to its queries.
3. PostgreSQL row-level security with `FORCE ROW LEVEL SECURITY` on every tenant table. The unit of work sets `app.current_tenant` per transaction. The application connects as `annexa_app`, which is neither a superuser nor `BYPASSRLS`. Migrations run as the owner role.

Cross-tenant jobs (outbox relay, login lookups) open a unit of work that sets `app.rls_bypass = on` explicitly, so bypassing is visible in code review.

The evidence table also has an append-only trigger, and `annexa_app` has no `UPDATE` or `DELETE` grant on it.

## Consequences

- Integration tests run as `annexa_app` and assert that raw SQL without a tenant sees nothing and cannot insert rows for another tenant.
- RLS is defence in depth, not a defence against SQL injection: a connection that can run arbitrary SQL could set the bypass flag. Parameterised queries remain the first line.
