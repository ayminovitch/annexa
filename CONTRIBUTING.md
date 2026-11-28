# Contributing

Thanks for taking the time to improve Annexa.

## Set up

```bash
docker compose up -d postgres redis
uv sync --all-packages --all-extras
uv run alembic upgrade head
annexa-admin seed-demo --password demo-password-2026
uv run uvicorn annexa.entrypoints.api:app --reload
```

The integration tests need two connection strings to a database with pgvector: one for the owner, used to migrate, and one for the restricted `annexa_app` role, used by the app.

```bash
export TEST_MIGRATION_DATABASE_URL=postgresql+asyncpg://annexa:annexa-owner-dev@127.0.0.1:5432/annexa_test
export TEST_DATABASE_URL=postgresql+asyncpg://annexa_app:annexa-app-dev@127.0.0.1:5432/annexa_test
uv run pytest
```

## Before opening a pull request

```bash
uv run ruff format . && uv run ruff check .
uv run mypy
uv run lint-imports
uv run pytest --cov
uv run annexa-admin eval
```

CI runs the same checks, plus migration round-trips, Bandit, CodeQL, a dependency audit, Terraform validation and an image scan.

## Conventions

- **Architecture.** Domain code doesn't import frameworks, and layers only depend downwards. `lint-imports` enforces both. New ports go in `application`, adapters in `infrastructure`, wiring in `entrypoints/di.py`.
- **Tenancy.** Every repository is tenant-scoped and every new table gets a row-level security policy in its migration. Add an integration test that proves one organisation can't read another's rows.
- **Errors.** Raise domain exceptions; the API turns them into RFC 9457 problem details and the console into an error page.
- **State changes.** Record an audit event for anything an auditor would ask about, in the same transaction as the change.
- **Rule pack changes.** Bump the pack version, cite the EUR-Lex source for each obligation, and add a test for the dates.
- **Commits.** Use [Conventional Commits](https://www.conventionalcommits.org/), for example `feat(scanner): detect Go modules`.

## Reporting security issues

Please don't open a public issue. See [SECURITY.md](SECURITY.md).
