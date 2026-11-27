# Annexa

**EU AI Act compliance as code.** Annexa finds the AI systems in a codebase, works out which EU AI Act obligations apply to each one and by when, and keeps a tamper-evident record of how those systems behave in production.

![Annexa dashboard: deadline timeline and register of AI systems](docs/images/dashboard.png)

> **Status: working prototype, built in public.** All 18 roadmap steps are implemented and tested, but several parts are still simplified on purpose (see [What is real and what is simplified](#what-is-real-and-what-is-simplified)). It is not ready for production use.
>
> **Not legal advice.** Annexa is an engineering tool. Its rule packs are illustrative and must be reviewed by qualified counsel before anyone relies on them.

## Why

Since the AI Act came into force, every company that ships AI features in the EU has to answer three questions for each system: what role it plays (provider, deployer, ...), which risk tier the system is in, and which articles apply by which date. The [Digital Omnibus on AI](https://digital-strategy.ec.europa.eu/en/faqs/digital-package), adopted in mid-2026, moved the stand-alone high-risk deadline to **2 December 2027**, and future amendments will move dates again.

Today those answers mostly live in spreadsheets that drift away from the code. Annexa treats compliance like any other engineering concern: discovered from source, versioned, tested, and checked in CI.

## How it works

```mermaid
flowchart LR
    subgraph Repo["Your repository"]
        CODE["Python code"]
    end
    subgraph CI["CI pipeline"]
        SCAN["annexa-scan<br/>AST scanner"]
    end
    subgraph Platform["Annexa platform"]
        WH["Drift webhook"]
        REG["AI system register"]
        ASSESS["Assessment workflow<br/>(LangGraph, human review)"]
        RULES["Rules engine<br/>(YAML rule packs)"]
        LEDGER["Evidence ledger<br/>(hash chain + Merkle root)"]
        DOCS["Document builders<br/>Annex IV, FRIA, Art. 50"]
        OUTBOX["Outbox + Celery worker"]
    end
    subgraph Runtime["Your AI system in production"]
        SDK["annexa-sdk<br/>OpenTelemetry + PII redaction"]
    end
    CODE --> SCAN -->|CycloneDX AI-BOM| WH --> REG
    REG --> ASSESS --> RULES
    SDK -->|POST /evidence| LEDGER
    LEDGER --> DOCS
    REG --> OUTBOX
```

The central design decision ([ADR 0001](docs/adr/0001-deterministic-core-probabilistic-edge.md)): **rules decide, models assist.** Which obligations apply, and by when, is computed by a deterministic rules engine from versioned YAML, so the same inputs always give the same answer and a legal change is a reviewed diff to a rule pack. Probabilistic components (screening, Q&A) only ever *propose*, and a human signs off.

## Features

| Area | What it does |
| --- | --- |
| **AI discovery** (`annexa-scan`) | Walks a Python codebase with the `ast` module, without executing any code, and detects AI SDK imports (OpenAI, Anthropic, LangChain, LangGraph, LlamaIndex, Transformers, PyTorch, ...). Prints a table or a CycloneDX 1.6 AI-BOM. Ships as its own package so it runs in CI without the platform. |
| **Obligations engine** | Versioned YAML rule packs, validated with Pydantic (`extra="forbid"`) and evaluated as pure functions from role and risk tier. No LLM in this path. |
| **AI system register** | `AISystem` aggregate with a guarded lifecycle: `draft → in_review → approved → stale → retired`. Invalid transitions raise domain errors (HTTP 409). |
| **Assessment workflow** | LangGraph `StateGraph` that screens a use case and then always pauses before `human_review` (`interrupt_before`), so a person can inspect, override and resume. |
| **Evidence ledger** | Each runtime event is canonical-JSON hashed (SHA-256) and chained to the previous entry per system. `GET /systems/{id}/ledger/verify` recomputes the chain, reports the first broken link, and returns a Merkle root. Ingestion is idempotent via an `Idempotency-Key` header (201 first time, 200 on replay). |
| **Telemetry SDK** (`annexa-sdk`) | `trace_llm_call()` context manager that opens an OpenTelemetry span and redacts e-mails and card numbers from prompts before they are recorded. |
| **Drift detection** | `POST /webhooks/github` takes a CI-produced AI-BOM, verifies an HMAC-SHA256 signature in constant time over the raw body (1 MiB cap), diffs it against the baseline, and moves an approved system to `stale` when its AI components change. |
| **Notifications** | Transactional outbox with retry, exponential backoff and a dead-letter state, relayed by a Celery worker using `FOR UPDATE SKIP LOCKED`. Webhook delivery is HTTPS-only with redirects disabled and private IP literals blocked. |
| **Compliance documents** | Template Method builders for Annex IV technical documentation, Article 27 FRIA and Article 50 transparency notices, with evidence links and a freshness score. |
| **MCP server** | Five tools for AI assistants: `search_regulation`, `explain_article`, `classify_use_case`, `get_system_obligations`, `latest_scan_summary`. |
| **Ask-the-Act** | JWT-protected `POST /ask-the-act` that streams an LLM answer over Server-Sent Events, behind an `LLMProvider` port (Gemini adapter included). |
| **Evals** | Golden dataset of labelled use cases, with accuracy, per-tier precision and recall, and a confusion matrix. CI fails if accuracy drops below 85%. |
| **Dashboard** | Server-rendered Jinja2 + HTMX page: a deadline timeline driven by the rule pack, the register, and a live use-case screener. No build step, fonts and scripts self-hosted (no third-party requests), auto-escaped output. |
| **Identity** | Tenants, users and five roles (owner, admin, compliance officer, engineer, auditor). Argon2id hashing, short-lived JWT access tokens, role policies. |
| **Platform** | FastAPI with a hand-written DI container, RFC 9457 `application/problem+json` errors, structured JSON logs (structlog), async SQLAlchemy 2.0 with a Unit of Work, Alembic, PostgreSQL 17 + pgvector, Redis, multi-stage non-root Docker image. |

## What is real and what is simplified

Being clear about this matters more for a compliance tool than for most projects.

- **Use-case screening is keyword-based.** The LangGraph workflow, the human-review interrupt and the eval harness are real, but the screening node matches keywords. It doesn't call an LLM yet, so expect false positives and negatives. The eval dataset is small (12 cases).
- **Ask-the-Act is not grounded yet.** The pgvector table and the embedding port exist, but answers are not yet retrieved from the Act's text and cited.
- **Rule pack coverage is narrow.** Version `2026.1.0` covers Article 5, Article 53 and the Annex III quality management system. Transparency (Article 50), deployer duties (Article 26) and AI literacy (Article 4) are not in it yet.
- **The register is not persisted.** `AISystem` is a domain model with no table or API yet. The dashboard shows four labelled demo systems, and drift detection uses an in-memory store.
- **There is no login endpoint.** Tokens are verified, but there is no flow to issue them yet.
- **The SDK traces but does not ship evidence.** It produces OpenTelemetry spans. Sending them to `POST /evidence` is up to the caller.

These are the next items on the roadmap.

## Architecture

Hexagonal (ports and adapters), organised by bounded context. The layer rules are enforced on every CI run by an [import-linter](https://github.com/seddonym/import-linter) contract, so the domain can never import infrastructure.

```mermaid
flowchart TB
    API["entrypoints<br/>FastAPI · DI container · MCP server · Celery worker · dashboard"]
    INFRA["infrastructure<br/>SQLAlchemy · Gemini · GitHub · HTTP sender"]
    APP["application<br/>use cases · ports · rules engine · LangGraph workflow"]
    DOM["domain<br/>entities · value objects · ledger · BOM diff · policies"]
    KERNEL["shared kernel<br/>ids · clock · base entity · errors"]
    API --> INFRA --> APP --> DOM --> KERNEL
```

```
src/annexa/
  shared/          kernel: typed IDs, Clock, BaseEntity, DomainError, Unit of Work
  identity/        tenants, users, roles, JWT, Argon2id, role policies
  inventory/       AISystem aggregate and lifecycle
  regulation/      regulation chunks (pgvector), LLM and embedding ports
  rules/           rule pack models and the obligations engine
  assessment/      LangGraph screening and human-review workflow
  evidence/        hash-chained ledger, Merkle roots, idempotent ingestion
  notifications/   transactional outbox, relay service, webhook sender
  drift/           CycloneDX diffing and the GitHub reporter
  documents/       Annex IV, FRIA and Article 50 builders
  evals/           golden-dataset classification eval
  entrypoints/     API, dashboard, MCP server, Celery worker, DI container
packages/
  annexa-scanner/  standalone AST scanner CLI
  annexa-sdk/      OpenTelemetry tracing and PII redaction
rulepacks/         versioned YAML obligation packs
evals/datasets/    golden use cases
migrations/        Alembic migrations
docs/adr/          architecture decision records
```

## Quickstart

Requirements: [uv](https://docs.astral.sh/uv/), Docker, Python 3.13.

**Run the whole stack** (PostgreSQL, Redis, migrations, API, worker):

```bash
docker compose up --build
```

Then open the dashboard at http://localhost:8000/dashboard and the API docs at http://localhost:8000/docs.

**Develop locally** against the containerised databases:

```bash
docker compose up -d postgres redis
cp .env.example .env                 # set JWT_SECRET, and GEMINI_API_KEY for Ask-the-Act
uv sync --all-packages
uv run alembic upgrade head
uv run uvicorn annexa.entrypoints.api:app --reload
```

**Scan a codebase** for AI components:

```bash
uv run annexa-scan scan ./path/to/project                # table
uv run annexa-scan scan ./path/to/project --format json  # CycloneDX 1.6 AI-BOM
```

**Run the MCP server** (stdio), for use from Claude Desktop, Cursor or any MCP client:

```bash
uv run python -m annexa.entrypoints.mcp_server
```

## Quality gates

Every push and pull request runs the same checks as below.

```bash
uv run ruff format --check .           # formatting
uv run ruff check .                    # lint
uv run mypy                            # strict type checking
uv run lint-imports                    # architecture contract
uv run pytest                          # unit + integration tests
uv run python -m annexa.evals.runner   # classification eval gate (>= 85% accuracy)
```

## Roadmap

Done:

- [x] Workspace, shared kernel, DI container and API
- [x] PostgreSQL, migrations, structured logging, problem+json errors
- [x] Tenants, roles, JWT authentication and role policies
- [x] AI system aggregate and lifecycle
- [x] AST scanner CLI with CycloneDX AI-BOM output
- [x] pgvector storage and the Ask-the-Act streaming endpoint
- [x] Deterministic obligations engine and rule packs
- [x] LangGraph assessment workflow with human-in-the-loop review
- [x] Telemetry SDK with PII redaction
- [x] Hash-chained evidence ledger with Merkle roots
- [x] Transactional outbox, Celery worker and safe webhook sender
- [x] AI-BOM drift detection via signed webhooks
- [x] Compliance document builders and an MCP server
- [x] Golden evals, dashboard, production Docker image and CI

Next:

- [ ] Persist the register (`ai_systems` table, CRUD API) and replace the in-memory drift store
- [ ] Login and API-key issuance; PostgreSQL row-level security policies
- [ ] Grounded Ask-the-Act: ingest the Act, retrieve with pgvector, cite articles
- [ ] LLM-backed screening behind the existing port, with a larger eval set
- [ ] Wider rule pack: Articles 4, 26, 27 and 50, and the Annex I date (2 August 2028)
- [ ] SDK exporter that ships evidence to `POST /evidence`
- [ ] More LLM providers behind `LLMProvider` (OpenAI, Anthropic, Mistral, local models)

## License

[Apache License 2.0](LICENSE). The dashboard bundles [Familjen Grotesk](https://github.com/Familjen-Sthlm/Familjen-Grotesk) and [Atkinson Hyperlegible Next](https://www.brailleinstitute.org/freefont/) under the SIL Open Font License, and [htmx](https://htmx.org) under the BSD Zero-Clause License; their license texts are in `src/annexa/entrypoints/static/`.

## Author

Built by [Aymen Hammami](https://aymen-hammami.com), senior backend engineer. Feedback and issues are welcome.
