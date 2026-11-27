# Annexa

**EU AI Act compliance as code.** Annexa finds the AI systems in your codebase, works out which AI Act obligations apply to each one and from when, routes every classification through human review, and keeps a tamper-evident record of how those systems behave in production.

![Annexa dashboard: deadline timeline and register of AI systems](docs/images/dashboard.png)

> **Not legal advice.** Annexa is an engineering tool. Its rule pack is illustrative and must be reviewed by qualified counsel before anyone relies on it.

## Why

Every company shipping AI features in the EU has to answer, per system: what role it plays (provider, deployer, ...), which risk tier it falls into, and which obligations apply by when. The [Digital Omnibus on AI](https://eur-lex.europa.eu/eli/reg/2026/1744/oj), published in July 2026, moved the stand-alone high-risk deadline to **2 December 2027** and the Annex I deadline to **2 August 2028**, and kept Article 50 transparency duties at 2 August 2026, with a grace period to 2 December 2026 for marking synthetic content from systems already on the market.

Those answers usually live in spreadsheets that drift away from the code. Annexa treats them like any other engineering concern: discovered from source, versioned, reviewed, tested and checked in CI.

## How it works

```mermaid
flowchart LR
    subgraph CI["Your CI"]
        SCAN["annexa-scan<br/>AST scanner"]
    end
    subgraph Platform["Annexa"]
        WH["Signed CI webhook"]
        REG["AI system register"]
        ASSESS["Screening + human review"]
        RULES["Rule pack engine"]
        LEDGER["Evidence ledger"]
        DOCS["Document drafts"]
        RAG["Ask-the-Act (RAG)"]
        OUTBOX["Outbox -> Slack, Teams, e-mail, webhooks"]
    end
    subgraph Runtime["Your AI system"]
        SDK["annexa-sdk"]
    end
    SCAN -->|CycloneDX AI-BOM| WH -->|AI components changed| REG
    REG --> ASSESS --> RULES
    SDK -->|redacted decisions| LEDGER --> DOCS
    REG --> OUTBOX
```

**Rules decide, models propose, people approve** ([ADR 0001](docs/adr/0001-deterministic-core-probabilistic-edge.md)). Obligations and dates come from a versioned YAML rule pack evaluated by pure functions. Screening, by keywords or an LLM, only produces a proposal; a compliance officer approves or overrides it, and both are recorded.

## Features

| Area | What it does |
| --- | --- |
| **AI discovery** | `annexa-scan` walks a Python codebase with the `ast` module, without executing it, and recognises over 50 AI SDKs, model libraries, biometric and vector-store packages. It records file and line, reads versions from lockfiles and writes a CycloneDX 1.6 AI-BOM with purls. |
| **Register** | AI systems with a guarded lifecycle (`draft → in_review → approved → stale → retired`), optimistic locking and repository links. |
| **Assessments** | Each review request stores the screening proposal. Approval or rejection needs `systems:approve`, records the reviewer, note and any override, and can require a second person. |
| **Screening** | Keyword patterns for Article 5, Annex I, Annex III, Article 50 and GPAI, plus an LLM classifier with structured output that falls back to keywords. Runs inside a LangGraph graph that pauses before human review. |
| **Obligations** | Rule pack `2026.2.0`: 17 obligations covering Articles 4, 5, 9–17, 26, 27, 43–49, 50, 53 and 72–73, the Annex I date, and the Omnibus changes, each linked to EUR-Lex. |
| **Evidence ledger** | Per-system SHA-256 hash chain of redacted runtime decisions. Concurrent writes are serialised per system; `Idempotency-Key` replays return 200 and reuse with a different body returns 409. The table is append-only at database level. Verification streams the chain and returns a domain-separated Merkle root. |
| **Drift detection** | CI posts a signed AI-BOM. Pull requests get an impact comment; merges update the baseline and send approved linked systems back to review. Deliveries are deduplicated. |
| **Ask-the-Act** | Ingests the Act from EUR-Lex, embeds it into pgvector (HNSW), retrieves the closest passages and streams an answer that cites articles, over Server-Sent Events. |
| **Documents** | Annex IV, Article 27 FRIA and Article 50 notice drafts built from recorded facts: classification, obligations, evidence statistics and ledger status. Missing information is listed as gaps, never filled with boilerplate claims. |
| **Notifications** | Transactional outbox written in the same transaction as the change. Lease-based delivery with jittered backoff and dead-lettering; Slack, Teams, signed webhooks and SMTP e-mail. Webhook delivery resolves DNS, rejects non-public addresses and pins the connection to the checked IP. |
| **Identity** | Tenants, users, five roles and ten permissions. Argon2id passwords, short-lived JWTs with issuer and audience checks, hashed scoped API keys for CI and the SDK, login rate limiting. |
| **Tenant isolation** | Explicit tenant in every unit of work, tenant filters in every repository, and PostgreSQL row-level security with a non-superuser application role ([ADR 0002](docs/adr/0002-tenant-isolation.md)). |
| **SDK** | `annexa-sdk` redacts e-mail addresses, IBANs, card numbers and phone numbers, emits OpenTelemetry `gen_ai.*` spans and records decisions in the ledger with safe retries. |
| **MCP server** | Tools for assistants: regulation search, article text, use-case screening, obligations and repository scanning restricted to a configured root. |
| **Platform** | RFC 9457 problem details for every error, request ids, security headers, request size limits, readiness probe, JSON logs, multi-stage non-root image, Compose stack with a Celery worker and scheduler. |

## Measured, not assumed

Screening quality is measured on data the classifier wasn't tuned on ([ADR 0004](docs/adr/0004-screening-and-evals.md)).

| Classifier | Regression set (60 cases) | Held-out set (20 cases) |
| --- | --- | --- |
| Keyword | 60/60 | 8/20, 12 under-classified |
| LLM | run `annexa-admin eval --llm` | run with `--dataset evals/datasets/holdout_use_cases.yaml` |

The keyword classifier is a fallback. Configure an LLM provider for real screening, and treat every result as a proposal.

## Architecture

Hexagonal, organised by bounded context. Two [import-linter](https://github.com/seddonym/import-linter) contracts run in CI: layers only depend downwards, and domain code never imports a framework.

```mermaid
flowchart TB
    API["entrypoints<br/>HTTP routers · DI container · CLI · MCP · Celery"]
    INFRA["infrastructure<br/>SQLAlchemy · pgvector · Gemini · OpenAI-compatible · GitHub · SMTP"]
    APP["application<br/>use cases · ports · rules engine · LangGraph workflow"]
    DOM["domain<br/>entities · value objects · ledger · BOM diff · policies"]
    API --> INFRA --> APP --> DOM
```

```
src/annexa/
  shared/          kernel, unit of work, LLM ports, safe HTTP, logging
  identity/        tenants, users, roles, permissions, API keys
  inventory/       AI system aggregate
  assessment/      screening, assessments, LangGraph workflow
  rules/           rule pack schema and engine
  evidence/        ledger and verification
  notifications/   outbox, targets, channel senders
  drift/           AI-BOM diffing, baselines, CI webhook
  regulation/      EUR-Lex parsing, retrieval, grounded answers
  documents/       compliance document builders
  evals/           classification evaluation
  entrypoints/     API, dashboard, CLI, MCP server, worker
packages/
  annexa-scanner/  standalone scanner CLI
  annexa-sdk/      tracing, redaction and evidence client
rulepacks/         versioned obligation packs
migrations/        Alembic migrations, including row-level security
```

## Quickstart

Requirements: Docker, and [uv](https://docs.astral.sh/uv/) with Python 3.13 for local development.

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec api annexa-admin bootstrap --tenant "Acme GmbH" --email you@acme.example
```

The dashboard is at http://localhost:8000/dashboard and the API reference at http://localhost:8000/docs. To enable LLM screening and Ask-the-Act, set `LLM_PROVIDER=gemini` with `GEMINI_API_KEY`, or `LLM_PROVIDER=openai_compatible` with `OPENAI_BASE_URL` and `OPENAI_API_KEY` (OpenAI, Mistral, Ollama, vLLM and others), then run `docker compose exec api annexa-admin ingest-act`.

A first session against the API:

```bash
TOKEN=$(curl -s localhost:8000/auth/token -H 'content-type: application/json' \
  -d '{"email":"you@acme.example","password":"..."}' | jq -r .access_token)

curl -s localhost:8000/systems -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"name":"Candidate Screener","description":"Ranks job applicants by CV","repository":"acme/hr-app"}'

curl -s -X POST localhost:8000/systems/$SYSTEM_ID/assessments -H "authorization: Bearer $TOKEN"
curl -s localhost:8000/systems/$SYSTEM_ID/obligations -H "authorization: Bearer $TOKEN"
```

Production setup, secrets and backups: [docs/operations.md](docs/operations.md). Drift checks from GitHub Actions: [docs/ci-integration.md](docs/ci-integration.md).

## Development

```bash
docker compose up -d postgres redis
uv sync --all-packages
uv run alembic upgrade head

uv run ruff format --check . && uv run ruff check .
uv run mypy
uv run lint-imports
TEST_DATABASE_URL=... TEST_MIGRATION_DATABASE_URL=... uv run pytest --cov
uv run annexa-admin eval
```

Integration tests run against PostgreSQL as the restricted application role, so row-level security is exercised for real. CI also checks migrations upgrade and downgrade cleanly, enforces coverage, runs the eval gate, audits dependencies and smoke-tests the image.

## Roadmap

- Anchor ledger Merkle roots outside the database (KMS signature or RFC 3161 timestamp)
- Persist LangGraph checkpoints for multi-step reviews
- Single sign-on (OIDC) and SCIM provisioning
- A web interface for the register beyond the demo dashboard
- Scanner support for JavaScript and TypeScript
- Article 6(3) exemption workflow and EU database registration export

## License

[Apache License 2.0](LICENSE). The dashboard bundles [Familjen Grotesk](https://github.com/Familjen-Sthlm/Familjen-Grotesk) and [Atkinson Hyperlegible Next](https://www.brailleinstitute.org/freefont/) under the SIL Open Font License and [htmx](https://htmx.org) under the Zero-Clause BSD License; their license texts are in `src/annexa/entrypoints/static/`.

## Author

Built by [Aymen Hammami](https://aymen-hammami.com), senior backend engineer. Issues and feedback are welcome.
