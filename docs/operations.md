# Operating Annexa

## Components

| Service | Role | Database role |
| --- | --- | --- |
| `api` | FastAPI app (`uvicorn`, `WEB_CONCURRENCY` workers) | `annexa_app` |
| `worker` | Celery worker: outbox delivery, housekeeping | `annexa_app` |
| `beat` | Celery scheduler, exactly one instance | none |
| `migrate` | One-off `alembic upgrade head` before each release | owner |
| `postgres` | PostgreSQL 17 with pgvector | |
| `redis` | Celery broker and rate limiter | |

## Secrets

Production refuses to start without these.

```bash
JWT_SECRET=$(openssl rand -hex 32)
SECRET_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
```

`SECRET_ENCRYPTION_KEY` encrypts per-tenant CI webhook secrets at rest. Losing it means rotating every tenant's webhook secret.

## First run

```bash
docker compose up -d --build
docker compose exec api annexa-admin bootstrap --tenant "Acme GmbH" --email owner@acme.example
docker compose exec api annexa-admin ingest-act
```

`bootstrap` prints the tenant id and the CI webhook secret once. `ingest-act` downloads the AI Act from EUR-Lex, embeds it with the configured provider and needs `LLM_PROVIDER` set.

## Database roles

`deploy/postgres/01-app-role.sh` creates `annexa_app` on first start of an empty volume and grants it table privileges, including on tables created by later migrations. Migration `0002` revokes `UPDATE` and `DELETE` on `evidence_entries` from that role. Point `DATABASE_URL` at `annexa_app` and `MIGRATION_DATABASE_URL` at the owner.

For a managed database, run the same SQL once as an administrator before the first migration.

## Health

- `GET /health/live`: the process is up. Use it for liveness.
- `GET /health/ready`: database and Redis respond. Use it for readiness and load balancer checks.

## Logs

JSON to stdout, one line per request with `request_id`, method, path, status and duration. Clients can send `X-Request-ID`; error bodies echo it.

## Backups

The evidence ledger is the system of record for audits. Back up PostgreSQL with point-in-time recovery. After a restore, run `GET /systems/{id}/ledger/verify` for each system and keep the returned Merkle roots with the backup report.

## Upgrades

1. Run `migrate` with the new image.
2. Roll `api`, `worker` and `beat`.

Migrations are tested upgrade, downgrade and upgrade again in CI, and `alembic check` fails the build if the models and migrations drift.
