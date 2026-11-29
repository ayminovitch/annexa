# Configuration

Annexa reads its settings from environment variables, or from a `.env` file next to the process. Copy `.env.example` to start. Names are case-insensitive, and empty values count as unset.

In production (`ENVIRONMENT=production`), Annexa refuses to start without `JWT_SECRET`, `SECRET_ENCRYPTION_KEY`, `LEDGER_SIGNING_KEY` and the key for the chosen language model provider. [Operations](../operations.md) explains how to generate and rotate them.

## Core

| Variable | Default | Purpose |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | `development`, `test` or `production`. Production hides the interactive API docs and enforces the required secrets. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. Logs are JSON. |
| `PUBLIC_URL` | `http://localhost:8000` | The address people use to reach Annexa. Used in links and to decide whether cookies are secure. |
| `TRUSTED_HOSTS` | `["*"]` | Host names Annexa answers to. Set it in production. |
| `DATABASE_URL` | local PostgreSQL | `postgresql+asyncpg://` URL for the restricted application role. |
| `DATABASE_POOL_SIZE` | `10` | Connections per process. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Rate limits, the job queue and the scheduler. |
| `MAX_REQUEST_BYTES` | `2097152` | Largest request body. Media inspection allows 25 MB. |

## Secrets

| Variable | Purpose |
| --- | --- |
| `JWT_SECRET` | Signs access tokens and console sessions. At least 32 characters. |
| `JWT_ACCESS_EXPIRES_MINUTES` | Access token lifetime. Default 15. |
| `SECRET_ENCRYPTION_KEY` | Fernet key that encrypts webhook secrets, two-step sign-in secrets and single sign-on client secrets at rest. |
| `LEDGER_SIGNING_KEY` | Ed25519 private key that signs evidence checkpoints. |
| `LEDGER_PREVIOUS_PUBLIC_KEYS` | JSON list of earlier public keys, so checkpoints signed before a rotation still verify. |
| `METRICS_TOKEN` | Bearer token required on `/metrics` when set. |

## Compliance behaviour

| Variable | Default | Purpose |
| --- | --- | --- |
| `SCREENING_MODE` | `auto` | `auto`, `keyword` or `llm`. See [Language models](../getting-started/language-models.md#choose-the-screening-mode). |
| `REQUIRE_FOUR_EYES_APPROVAL` | `false` | Stop the person who requested a screening from approving it. |
| `RULEPACK_PATH` | bundled pack | Use a different rule pack, such as one your counsel maintains. |
| `CATALOG_PATH` | bundled catalogue | Use your own catalogue of AI tools. |
| `EVIDENCE_RETENTION_DAYS` | unset | Delete evidence older than this, minimum 30. Unset keeps it forever. |
| `AUDIT_RETENTION_DAYS` | unset | Delete audit events older than this, minimum 90. |

## Language models

| Variable | Purpose |
| --- | --- |
| `LLM_PROVIDER` | `none`, `openrouter`, `anthropic`, `gemini` or `openai_compatible`. |
| `EMBEDDING_PROVIDER` | `auto`, `none`, `openrouter`, `gemini` or `openai_compatible`. |
| `LLM_TIMEOUT_SECONDS` | Per-call timeout. Default 60. |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_EMBEDDING_MODEL` | OpenRouter settings. |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Anthropic settings. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_EMBEDDING_MODEL` | Google Gemini settings. |
| `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL` | Any OpenAI-compatible server. |
| `RAG_TOP_K` | Articles retrieved per Ask the Act question. Default 6. |
| `RATE_LIMIT_LLM_PER_MINUTE` | Model calls per organisation per minute. Default 30. |

## Integrations

| Variable | Purpose |
| --- | --- |
| `GITHUB_TOKEN` | Lets drift checks comment on pull requests. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | E-mail notifications. |
| `MAX_WEBHOOK_BYTES` | Largest AI-BOM accepted from CI. Default 1 MB. |
| `RATE_LIMIT_LOGIN_PER_MINUTE` | Sign-in attempts per address per minute. Default 10. |

## Observability

| Variable | Purpose |
| --- | --- |
| `SENTRY_DSN` | Send errors to Sentry. Needs the `observability` extra. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Send traces over OTLP. Needs the `observability` extra. |
| `DEMO_LOGIN_EMAIL` | E-mail of an auditor account that anyone can enter with one click from the sign-in page. For a [public demo](../operations.md#run-a-public-demo) only. |
| `DASHBOARD_DEMO_ENABLED` | Serve the public sample dashboard at `/dashboard`. On by default outside production. |
