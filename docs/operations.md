# Operating Annexa

## Components

| Service | Role | Database role |
| --- | --- | --- |
| `api` | FastAPI app and web console (`uvicorn`, `WEB_CONCURRENCY` workers) | `annexa_app` |
| `worker` | Celery worker: outbox delivery, ledger checkpoints, monitoring checks, regulation watch, retention, housekeeping | `annexa_app` |
| `beat` | Celery scheduler, exactly one instance | none |
| `migrate` | `annexa-admin db-init` and `alembic upgrade head` before each release | owner |
| `postgres` | PostgreSQL 16 or 17 with pgvector | |
| `redis` | Celery broker and rate limiter (Redis or Valkey) | |

Scheduled jobs:

| Job | Every | What it does |
| --- | --- | --- |
| `relay-outbox` | 10 s | Delivers notifications and e-mails |
| `sign-ledger-checkpoints` | 1 h | Signs the head of every ledger that changed |
| `apply-retention` | 1 day | Purges evidence and audit events past retention |
| `purge-webhook-deliveries` | 1 day | Forgets CI delivery ids older than 30 days |

## Secrets

Production refuses to start without these.

```bash
JWT_SECRET=$(openssl rand -hex 32)
SECRET_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
LEDGER_SIGNING_KEY=$(python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())")
METRICS_TOKEN=$(openssl rand -hex 24)
```

| Secret | Protects | If lost |
| --- | --- | --- |
| `JWT_SECRET` | Access, MFA and SSO tokens | Everyone signs in again |
| `SECRET_ENCRYPTION_KEY` | Webhook secrets, MFA secrets and OIDC client secrets at rest | Rotate CI webhook secrets, re-enrol MFA, re-enter OIDC settings |
| `LEDGER_SIGNING_KEY` | Checkpoint signatures | Old checkpoints stay verifiable only if you kept the public key (see rotation below) |
| `METRICS_TOKEN` | `/metrics` | Issue a new one and update the scraper |

The Terraform module generates all four and stores them in Secrets Manager.

## First run

```bash
docker compose up -d --build
docker compose exec api annexa-admin bootstrap --tenant "Acme GmbH" --email owner@acme.example
docker compose exec api annexa-admin doctor
docker compose exec api annexa-admin ingest-act
```

`bootstrap` prints the organisation id and the CI webhook secret once. `doctor` checks the database, Redis, the language model, embeddings, the regulation index and the rule pack. `ingest-act` downloads the AI Act from EUR-Lex and embeds it with the configured provider.

## Database roles

The API and worker connect as `annexa_app`, a role without superuser or `BYPASSRLS`, so row-level security applies to every query. Migrations run as the owner.

- With Docker Compose, `deploy/postgres/01-app-role.sh` creates the role on first start.
- With a managed database, `annexa-admin db-init` does the same from Python: it creates the `vector` extension if missing, creates or updates `annexa_app` with `APP_DB_PASSWORD`, and grants it access. It is idempotent and the Terraform migrate task runs it every time.

Migrations revoke `UPDATE` on `evidence_entries`, `audit_events` and `ledger_checkpoints`. Deleting evidence or audit events is only possible inside the retention job's transaction, which sets a guard that the append-only triggers check.

## Retention

`EVIDENCE_RETENTION_DAYS` (at least 30) and `AUDIT_RETENTION_DAYS` (at least 90) are unset by default, which keeps everything. When set, the daily job:

1. Deletes evidence older than the window, but only up to the newest signed checkpoint, so every purge is covered by a signature.
2. Deletes audit events older than their window.

After a purge, `GET /systems/{id}/ledger/verify` starts from the checkpoint and reports `first_sequence`. New entries continue the same chain.

Choose windows with your counsel. Article 19 sets a floor of six months for logs of high-risk systems; Article 18 keeps technical documentation for ten years.

## Ledger key rotation

1. Read the current public key from `GET /.well-known/annexa-ledger-key`.
2. Add it to `LEDGER_PREVIOUS_PUBLIC_KEYS` (a JSON list).
3. Set a new `LEDGER_SIGNING_KEY` and deploy.

New checkpoints carry the new `key_id`; old ones still verify against the previous key.

## Health and metrics

- `GET /health/live`: the process is up. Use it for liveness.
- `GET /health/ready`: database and Redis respond. Use it for readiness and load balancer checks.
- `GET /metrics`: Prometheus format, with `Authorization: Bearer $METRICS_TOKEN`. Returns 404 in production when no token is set. Under several Uvicorn workers the image sets `PROMETHEUS_MULTIPROC_DIR` so counters are aggregated across processes.

`deploy/observability` contains a scrape config and alert rules for error rate, latency, outbox backlog, dead letters, overdue Article 73 incidents and failing LLM calls.

Set `OTEL_EXPORTER_OTLP_ENDPOINT` to send traces for HTTP, SQL and outbound HTTP calls, and `SENTRY_DSN` to report exceptions. Authorization headers, cookies, webhook signatures and request bodies are scrubbed before sending.

## Logs

JSON to stdout, one line per request with `request_id`, method, path, status and duration. Clients can send `X-Request-ID`; error bodies echo it, and audit events store it.

## Backups and restore drills

The evidence ledger is the system of record for audits. Back up PostgreSQL with point-in-time recovery.

After a restore:

1. Run `GET /systems/{id}/ledger/verify` for each system. `valid` must be true and `checkpoint_failures` empty.
2. Compare the newest checkpoint per system with a copy kept outside the database, for example the signed checkpoints you exported to your audit archive. A restore that silently dropped recent evidence shows up as a missing checkpoint.

## Data protection requests

| Request | How |
| --- | --- |
| Erase a user (Article 17 GDPR) | `POST /users/{id}/erase` as owner or admin. The e-mail is replaced, sessions and MFA are removed; audit history keeps the user id only. |
| Export an organisation | `GET /tenant/export` as owner. Streams NDJSON with the organisation, users without secrets, systems, assessments, incidents, evidence and audit events. |
| Delete an organisation | `DELETE /tenant` as owner with `{"confirm_name": "<exact name>"}`. Removes every row, evidence included, in one transaction. |

## Serious incident runbook

1. Record the incident on the system page as soon as you're aware. The reporting deadline is computed from that moment.
2. Report to the market surveillance authority, then mark the incident reported with the authority and its reference.
3. Close it with the resolution once corrective action is done.

`annexa_incidents_overdue` above zero pages on-call through the bundled alert rule.

## Upgrades

1. Run the migrate task with the new image.
2. Roll `api`, `worker` and `beat`.

Migrations are tested upgrade, downgrade and upgrade again in CI, and `alembic check` fails the build if the models and migrations drift.

## Verifying a release

```bash
cosign verify ghcr.io/ayminovitch/annexa:0.4.1 \
  --certificate-identity-regexp "https://github.com/ayminovitch/annexa/.github/workflows/release.yml@.*" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## Run a public demo

A public demo lets people explore Annexa without installing it. Visitors enter a sample organisation with one click, as its compliance officer to try everything or as its auditor to only look.

Use a dedicated instance with its own database. Never turn this on for an instance with real data: anyone who finds it can read the demo organisation.

1. Deploy as usual, with `ENVIRONMENT=production` and real secrets.
2. Load the sample organisation:

    ```bash
    annexa-admin seed-demo
    ```

    Don't share the printed password. The demo works without it.

3. Turn on the one-click entry and restart:

    ```bash
    DEMO_LOGIN_EMAIL=compliance@nordhr.example
    ```

    Use `auditor@nordhr.example` instead for a read-only demo.

The sign-in page now offers **Explore the demo**. Annexa only allows this for an active account whose role can't manage users, API keys or integrations, so a demo can never be an owner or admin, and it refuses password and two-step sign-in changes on that account, so visitors can't take it over or lock others out. Each entry is recorded in the audit log as `auth.demo_login` and counts towards the sign-in rate limit.

With the compliance officer, visitors can change the demo data, so rebuild it every night with `annexa-admin reset-demo`; the *Hosted jobs* workflow in [Host a free demo](free-hosting.md) does this for you. A read-only auditor demo needs no reset. Set `DASHBOARD_DEMO_ENABLED=true` as well if you want the public sample dashboard at `/dashboard`.
