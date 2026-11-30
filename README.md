# Annexa

[![CI](https://github.com/ayminovitch/annexa/actions/workflows/ci.yml/badge.svg)](https://github.com/ayminovitch/annexa/actions/workflows/ci.yml)
[![CodeQL](https://github.com/ayminovitch/annexa/actions/workflows/codeql.yml/badge.svg)](https://github.com/ayminovitch/annexa/actions/workflows/codeql.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)
[![Docs](https://img.shields.io/badge/docs-ayminovitch.github.io%2Fannexa-14213d.svg)](https://ayminovitch.github.io/annexa/)
[![Live demo](https://img.shields.io/badge/live%20demo-annexa--nc1l.onrender.com-ffcc00.svg)](https://annexa-nc1l.onrender.com/console/login)

**EU AI Act compliance as code.** Annexa finds the AI systems in your codebase, works out which AI Act obligations apply to each one and from when, routes every classification through human review, and keeps a signed, tamper-evident record of how those systems behave in production.

**[Try the live demo](https://annexa-nc1l.onrender.com/console/login)**: click *Explore the demo* to step into a sample organisation as its compliance officer and try everything; it resets every night. It runs on a free server, so the first visit can take up to a minute to wake up.

https://github.com/user-attachments/assets/5114f529-a3bf-49ee-9ed9-38ca507b2afc

![Home in the Annexa console: the task deck, today's goal, the road to the next deadline and team momentum](docs/images/console-home.png)

![The register: deadline timeline and AI systems](docs/images/console-register.png)

**[Read the documentation](https://ayminovitch.github.io/annexa/)** for a quickstart, guides for compliance officers, engineers and auditors, and the API reference.

> **Not legal advice.** Annexa is an engineering tool. Its rule pack is a good-faith reading of the AI Act and the Digital Omnibus, and must be reviewed by qualified counsel before anyone relies on it.

## Why

Every company shipping AI features in the EU has to answer, per system: what role it plays (provider, deployer, ...), which risk tier it falls into, and which obligations apply by when. The [Digital Omnibus on AI](https://eur-lex.europa.eu/eli/reg/2026/1744/oj), published in July 2026, moved the stand-alone high-risk deadline to **2 December 2027** and the Annex I deadline to **2 August 2028**, kept Article 50 transparency duties at 2 August 2026, and added new Article 5 prohibitions from 2 December 2026.

Those answers usually live in spreadsheets that drift away from the code. Annexa treats them like any other engineering concern: discovered from source, versioned, reviewed, tested and checked in CI.

## How it works

```mermaid
flowchart LR
    subgraph CI["Your CI"]
        SCAN["annexa-scan<br/>Python · JS/TS · notebooks"]
    end
    subgraph Platform["Annexa"]
        WH["Signed CI webhook"]
        REG["AI system register"]
        ASSESS["Screening + human review"]
        RULES["Rule pack engine"]
        LEDGER["Evidence ledger<br/>signed checkpoints"]
        COMP["Incidents · registration · documents"]
        RAG["Ask the Act (RAG)"]
        OUTBOX["Outbox → Slack, Teams, e-mail, webhooks, tickets"]
    end
    subgraph Runtime["Your AI system"]
        SDK["annexa-sdk"]
        OTEL["OpenTelemetry<br/>gen_ai spans"]
    end
    SCAN -->|CycloneDX AI-BOM| WH -->|AI components changed| REG
    REG --> ASSESS --> RULES
    SDK -->|redacted decisions| LEDGER --> COMP
    OTEL -->|OTLP traces| LEDGER
    REG --> OUTBOX
```

**Rules decide, models propose, people approve** ([ADR 0001](docs/adr/0001-deterministic-core-probabilistic-edge.md)). Obligations and dates come from a versioned YAML rule pack evaluated by pure functions. Screening, by keywords or an LLM, only produces a proposal; a compliance officer approves or overrides it, and both are recorded.

![A system page: status, risk tier, assessment history and obligations with dates](docs/images/console-system.png)

## Features

### Compliance

| Area | What it does |
| --- | --- |
| **Register** | AI systems with a guarded lifecycle (`draft → in_review → approved → stale → retired`), optimistic locking and repository links. |
| **Screening and review** | Keyword patterns for Article 5, Annex I, Annex III, Article 50 and GPAI, plus an LLM classifier with structured output that falls back to keywords, inside a LangGraph graph that pauses for human review. Approval needs `systems:approve` and can require a second person. |
| **Article 6(3)** | Reviewers can classify an Annex III system below high-risk with a recorded rationale. Annexa refuses the exemption when the system profiles people, and adds the Article 6(4) and 49(2) documentation and registration duty. |
| **Obligations** | Rule pack `2026.3.0`: 19 obligations across Articles 4, 5, 6, 8–17, 26, 27, 43, 48–50, 53, 72 and 73, each with its date under the Omnibus and a EUR-Lex link. When the pack changes, the review queue lists systems decided under an older version. |
| **Serious incidents** | Article 73 incidents with the reporting clock computed from awareness: 15 days, 10 after a death, 2 for critical infrastructure or widespread infringements. Overdue incidents raise an alert. |
| **Registration and documents** | Annex IV, Article 27 FRIA and Article 50 notice drafts built from recorded facts, downloadable as Word, PDF or Markdown, plus Annex VIII registration data as Word or JSON with a list of missing fields. Gaps are listed at the top of each draft, never filled with boilerplate. |
| **AI you buy** | A catalogue of 14 common AI tools (assistants, coding, help-desk agents, meetings, recruitment, sales, translation, image and voice) adds a bought tool in one click. Suppliers answer a questionnaire through a 30-day link without an account; the questions follow the system's approved risk tier, missing answers are flagged, and answers are due for review after a year. |
| **AI literacy** | Article 4 training: three starter modules, custom modules with groups and renewal periods, people imported from a spreadsheet, personal links where each person reads and confirms their modules without an account, completions recorded from other systems, coverage by module, and a CSV of every completion. |
| **Post-market monitoring** | OTLP/HTTP JSON ingestion at `/otlp/v1/traces` turns `gen_ai.*` spans into ledger entries without code changes, keeping only metadata and redacting personal data. Each system gets a 12-week report and alerts when overrides rise, outcomes shift, latency grows, evidence stops, or a group's favourable-outcome rate falls below four-fifths of the best. A daily job sends `monitoring.alert` when alerts change. |
| **Trust page** | An opt-in public page per organisation lists the AI systems it chooses, with a public summary, risk tier, supplier and Article 50 status, plus how classifications are governed. Never shows descriptions, evidence or gaps. A drafting tool answers the AI questions in customer due-diligence questionnaires from the register, marks what needs human input, optionally polishes the wording with the configured model, and exports to Word or CSV. |
| **Article 50 transparency** | A per-system questionnaire maps answers to each Article 50 duty (chatbot disclosure, machine-readable marking, emotion recognition, deepfakes, public-interest text, accessibility) and marks it covered, missing, exempt or not applicable. Generates disclosure wording in English, French, German and Spanish, checks a chatbot's opening message for a clear AI disclosure, and inspects generated files for C2PA content credentials and IPTC AI source types. Marks generated files with an IPTC AI source type and, given a certificate, signed C2PA content credentials, and ships an `<ai-disclosure>` web component that drops the notice into a chat widget or beside generated media. |
| **Ask the Act** | Ingests the Act from EUR-Lex into pgvector (HNSW) and streams answers that cite the articles they come from. |

### Evidence and discovery

| Area | What it does |
| --- | --- |
| **Evidence ledger** | Per-system SHA-256 hash chain of redacted runtime decisions, append-only at database level. `Idempotency-Key` replays return 200; reuse with a different body returns 409. Verification streams the chain and returns a domain-separated Merkle root ([ADR 0003](docs/adr/0003-evidence-ledger.md)). |
| **Regulation watch** | A daily check of the AI Act's official sources (EUR-Lex, the AI Act Service Desk, the Commission's policy page and CEN-CENELEC) records the lines that changed, puts a card on Home and sends `regulation.changed`. Sources are a YAML file you can extend. |
| **Other frameworks** | Maps the same records to the 38 Annex A controls of ISO/IEC 42001, the 19 categories of the NIST AI RMF and the GDPR articles that meet the AI Act, with each control marked evidenced, partly evidenced, gap, not applicable or outside Annexa from live data. Exports a CSV to start a Statement of Applicability. The mapping is a YAML file you can replace. |
| **Audit pack** | One click on a system page, or `GET /systems/{id}/audit-pack`, produces a zip with the register entry, decisions, obligations, Annex VIII data, PDF drafts, Article 50 answers, supplier answers, monitoring report, incidents, audit events and the full evidence ledger. A manifest of SHA-256 digests is signed with the ledger key, so it checks with `sha256sum` and `openssl`. `annexa-admin verify-pack` also rebuilds the evidence chain and its signed checkpoints offline. |
| **Signed checkpoints** | Every hour the worker signs each chain head and Merkle root with Ed25519. The public key is at `/.well-known/annexa-ledger-key`, so an auditor can check a checkpoint without trusting the database. Retention purges old entries only behind a signed checkpoint, and verification resumes from it. |
| **AI discovery** | `annexa-scan` reads Python, JavaScript, TypeScript and Jupyter notebooks without running them. It recognises 59 Python and 37 npm AI packages plus model identifiers like `gpt-4.1-mini` or `meta-llama/Llama-3.1-8B-Instruct`, reads versions from lockfiles and writes a CycloneDX 1.6 AI-BOM. |
| **Drift detection** | A GitHub Action posts the signed AI-BOM. Pull requests get an impact comment; merges update the baseline and send approved linked systems back to review. |
| **SDK** | `annexa-sdk` redacts e-mail addresses, IBANs, card and phone numbers, emits OpenTelemetry `gen_ai.*` spans, records decisions with safe retries and marks generated files. |

### Platform

| Area | What it does |
| --- | --- |
| **Home** | Each person lands on a deck of the tasks that need them, built from the records: reviews, Article 50 gaps, supplier answers, missing evidence, monitoring alerts, incident deadlines, training, regulation changes and dates within three weeks. One card at a time, most urgent first, each with why it matters and how many readiness points it adds. **E** acts, **S** snoozes to Monday, **H** hands it to a colleague. A daily goal ring, the road to the next deadline through four stages (Registered, Classified, Evidenced, Audit-ready) and eight weeks of team momentum from the audit log. |
| **Web console** | Server-rendered pages for everything above, in a sidebar grouped as Home, Systems (register, reviews, incidents), People (AI literacy, suppliers), Reports (frameworks, trust page, regulation watch, audit log), Ask the Act and Settings. Cookie sessions with refresh, CSRF double-submit plus Fetch Metadata checks, no third-party scripts. |
| **Identity** | Argon2id passwords, 15-minute access tokens re-checked against the user on every request, rotating refresh tokens with reuse detection, password reset by e-mail, TOTP two-step sign-in with recovery codes, and per-organisation OIDC single sign-on with PKCE. Five roles, eleven permissions, scoped API keys. |
| **Tenant isolation** | Explicit tenant in every unit of work, tenant filters in every repository, and PostgreSQL row-level security with a non-superuser application role ([ADR 0002](docs/adr/0002-tenant-isolation.md)). |
| **Audit and GDPR** | Append-only audit log of every change with actor, IP and request id. User erasure, a full organisation export as NDJSON, and organisation deletion with typed confirmation. |
| **Notifications and tickets** | Transactional outbox with leases, jittered backoff and dead-lettering to Slack, Teams, webhooks and SMTP, or as issues in GitHub, Jira and Linear with a link back to the system. A Slack app target adds **Approve as proposed** and **Send back** buttons to review requests; the decision needs a reason, is checked against the signing secret, and is recorded under the matching Annexa account with the same permissions and four-eyes rule as the console. Tracker tokens are encrypted at rest and never returned. Webhook delivery resolves DNS, rejects non-public addresses and pins the checked IP. |
| **Observability** | Prometheus RED metrics per route, LLM call metrics and gauges for outbox backlog, stale systems and overdue incidents; alert rules included. Optional OpenTelemetry tracing and Sentry with header scrubbing. JSON logs with request ids. |
| **Language models** | OpenRouter, Anthropic, Gemini and any OpenAI-compatible endpoint, with separate embedding providers. `annexa-admin doctor` checks every dependency live. |

## Measured, not assumed

Screening quality is measured on data the classifier wasn't tuned on ([ADR 0004](docs/adr/0004-screening-and-evals.md)).

| Classifier | Regression set (60 cases) | Held-out set (20 cases) | Conversational set (18 cases) |
| --- | --- | --- | --- |
| Keyword | 60/60 | 9/20, 11 under-classified | 15/18 |
| LLM: `google/gemini-2.5-flash` via OpenRouter | 56/60, 0 under-classified | **20/20** | **18/18** |

The first run showed one systematic weak spot: assistants that talk to people (an AI phone receptionist, a banking app assistant) rated minimal risk instead of carrying the Article 50(1) duty to say they're an AI. The screening prompt now treats any conversational system as at least Article 50(1), checked against 18 cases written after the change. Every remaining miss errs on the strict side: stadium biometric identification and in-store emotion measurement rated prohibited, a speech assistant in a children's toy rated prohibited rather than a high-risk product, and card fraud detection rated high-risk although Annex III excludes it. The held-out score includes the receptionist case that motivated the fix, so read it with that in mind. Every result is a proposal a person approves, and the keyword classifier is only a fallback. Run `annexa-admin eval --llm` against your own model before relying on it.

On a 2-vCPU machine running everything, the API sustained 107 evidence writes per second at 40 concurrent users with no errors, and 16 ms median write latency at 10 users. Method and limits: [docs/performance.md](docs/performance.md).

## Quickstart

Requirements: Docker, and [uv](https://docs.astral.sh/uv/) with Python 3.13 for local development.

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec api annexa-admin seed-demo
```

`seed-demo` creates a sample organisation with four systems, evidence, a drift event and an open incident, and prints the sign-in details. Open http://localhost:8000/console and sign in to land on Home. To start from an empty organisation instead, run `annexa-admin bootstrap --tenant "Acme GmbH" --email you@acme.example`.

### Language models through OpenRouter

Put your key in `.env`:

```bash
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-...
OPENROUTER_MODEL=google/gemini-2.5-flash
OPENROUTER_EMBEDDING_MODEL=openai/text-embedding-3-small
```

Then check the connection, load the Act and measure the LLM classifier:

```bash
docker compose up -d
docker compose exec api annexa-admin doctor
docker compose exec api annexa-admin ingest-act
docker compose exec api annexa-admin eval --llm --dataset evals/datasets/holdout_use_cases.yaml
```

Anthropic (`LLM_PROVIDER=anthropic`), Gemini and OpenAI-compatible servers such as vLLM or Ollama work the same way. See `.env.example`.

## Deploy

- **AWS:** [deploy/terraform/aws](deploy/terraform/aws) runs the API, worker and scheduler on ECS Fargate with RDS PostgreSQL 17, ElastiCache Valkey, an ALB and Secrets Manager. Validated with `terraform validate` and tflint in CI.
- **Free demo:** [render.yaml](render.yaml) deploys the web app on Render's free plan with a Neon database and Upstash Redis, and a scheduled GitHub workflow runs the background jobs and resets the demo nightly. Step by step: [docs/free-hosting.md](docs/free-hosting.md).
- **Anywhere with containers:** `docker-compose.yaml` is the reference topology. Operations, secrets, backups and key rotation: [docs/operations.md](docs/operations.md).
- **Releases:** tagged releases publish multi-arch images to `ghcr.io/ayminovitch/annexa`, signed with Sigstore cosign, with build provenance, an SPDX SBOM and Annexa's own AI-BOM attached.

## Drift checks from CI

```yaml
- uses: actions/checkout@v7
- uses: ayminovitch/annexa@v0.4.1
  with:
    webhook-url: ${{ vars.ANNEXA_URL }}/webhooks/ci/${{ vars.ANNEXA_ORGANISATION_ID }}
    webhook-secret: ${{ secrets.ANNEXA_WEBHOOK_SECRET }}
```

Details: [docs/ci-integration.md](docs/ci-integration.md).

## Architecture

Hexagonal, organised by bounded context. Two [import-linter](https://github.com/seddonym/import-linter) contracts run in CI: layers only depend downwards, and domain code never imports a framework.

```mermaid
flowchart TB
    API["entrypoints<br/>HTTP API · console · DI container · CLI · MCP · Celery"]
    INFRA["infrastructure<br/>SQLAlchemy · pgvector · LLM providers · OIDC · GitHub · SMTP · metrics"]
    APP["application<br/>use cases · ports · rules engine · LangGraph workflow"]
    DOM["domain<br/>entities · value objects · ledger · incidents · BOM diff · policies"]
    API --> INFRA --> APP --> DOM
```

```
src/annexa/
  shared/          kernel, unit of work, audit trail, signing, secret encryption, LLM ports, safe HTTP
  identity/        tenants, users, sessions, MFA, OIDC, roles, API keys
  inventory/       AI system aggregate
  assessment/      screening, assessments, LangGraph workflow
  compliance/      Home, incidents, Article 50, suppliers, AI literacy, monitoring,
                   trust page, framework mapping, Slack approvals, GDPR tooling
  rules/           rule pack schema and engine
  evidence/        ledger, checkpoints, retention, verification
  notifications/   outbox, targets, channel senders, tickets, Slack app
  drift/           AI-BOM diffing, baselines, CI webhook
  regulation/      EUR-Lex parsing, retrieval, grounded answers, regulation watch
  documents/       compliance document builders, signed audit packs
  evals/           classification evaluation
  config/          settings
  entrypoints/     API, console, CLI, MCP server, worker, telemetry
packages/
  annexa-scanner/     standalone scanner CLI and GitHub Action
  annexa-sdk/         tracing, redaction and evidence client
  annexa-disclosure/  <ai-disclosure> web component for Article 50 notices
deploy/            Dockerfile, Terraform for AWS, Prometheus rules
rulepacks/         versioned obligation packs
migrations/        Alembic migrations, including row-level security
```

## Production readiness

What is in place: tenant isolation enforced by the database, signed and verifiable evidence, MFA and SSO, an audit trail, rate limits, request size limits, security headers and CSP, secrets checked at startup, health and readiness probes, metrics and alerts, signed container releases, dependency and image scanning, migrations tested in both directions, and a load test with published numbers.

What you still own before relying on it:

- **Legal review of the rule pack** for your sector and Member State.
- **Your own LLM evaluation.** Run the held-out eval with the model you choose and add cases from your domain.
- **An independent security review** or penetration test of your deployment.
- **Operational drills:** restore a backup, verify the ledgers against stored checkpoints, rotate the ledger key, and fail over the database.

## Development

```bash
docker compose up -d postgres redis
uv sync --all-packages --all-extras
uv run alembic upgrade head

uv run ruff format --check . && uv run ruff check .
uv run mypy
uv run lint-imports
TEST_DATABASE_URL=... TEST_MIGRATION_DATABASE_URL=... uv run pytest --cov
uv run annexa-admin eval
```

Integration tests run against PostgreSQL as the restricted application role, so row-level security is exercised for real. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

- Anchor checkpoints outside the operator's control with an RFC 3161 timestamp or a transparency log
- SCIM provisioning
- Persist LangGraph checkpoints for multi-step reviews
- Scanner support for Java and Go

## License

Copyright 2026 Aymen Hammami. Licensed under the [Apache License 2.0](LICENSE); keep the [NOTICE](NOTICE) file with any copy or derived work. The Annexa name isn't covered by the license. The console bundles [Familjen Grotesk](https://github.com/Familjen-Sthlm/Familjen-Grotesk) and [Atkinson Hyperlegible Next](https://www.brailleinstitute.org/freefont/) under the SIL Open Font License and [htmx](https://htmx.org) under the Zero-Clause BSD License; their license texts are in `src/annexa/entrypoints/static/`.

## Author

Built by [Aymen Hammami](https://aymen-hammami.com), senior backend engineer. Issues and feedback are welcome.
