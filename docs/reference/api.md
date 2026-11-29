# HTTP API

Everything in the console is also available over a JSON API.

[Open the API reference](../api.html){ .md-button .md-button--primary }

The reference is generated from the code on every release. A running instance also serves it at `/docs`, and the raw document at `/openapi.json`, unless `ENVIRONMENT=production`. You can produce it yourself with `annexa-admin openapi`.

## Authentication

Send a bearer token in the `Authorization` header. Two kinds work:

API keys
:   Created under **Settings → API keys** with limited scopes. Best for services and CI. See [roles and permissions](roles.md#api-keys).

Access tokens
:   `POST /auth/token` with an e-mail and password returns a 15-minute access token and a refresh token. Exchange the refresh token at `POST /auth/refresh`; each one works once. Accounts with two-step sign-in get a challenge to complete at `POST /auth/mfa/verify`.

## Conventions

- Request and response bodies are JSON, except file uploads (multipart) and exports (NDJSON).
- Errors use RFC 9457 problem details, `application/problem+json`, with a `type`, `title`, `status` and `detail`.
- Updates that could collide take a version number and return `409` when it's out of date.
- `POST /evidence` requires an `Idempotency-Key` header.
- Rate limits return `429` with a `Retry-After` header.
- Every response carries an `X-Request-ID`, which also appears in logs and the audit trail.

## Main resources

| Path | Purpose |
| --- | --- |
| `/systems` | The register: create, read, update and retire systems. |
| `/systems/{id}/assessments` | Request a screening and decide on it. |
| `/systems/{id}/obligations` | Duties that apply to an approved system. |
| `/systems/{id}/documents/{type}` | Annex IV, FRIA and Article 50 drafts as Markdown, Word or PDF. |
| `/systems/{id}/registration` | Annex VIII registration data as JSON or Word. |
| `/systems/{id}/transparency` | Article 50 answers, findings and notices. |
| `/transparency/mark-media` | Add IPTC metadata and, with a certificate, signed C2PA credentials to a generated file. |
| `/catalog/ai-tools`, `/systems/from-catalog` | The catalogue of common AI tools, and adding one to the register. |
| `/systems/{id}/supplier` | Supplier details, the questionnaire link and the supplier's answers. |
| `/suppliers` | Every bought system with its questionnaire status. |
| `/literacy` | AI literacy modules, people, links and completions. |
| `/trust-page` | The organisation's public trust page settings. |
| `/trust/answers` | Draft answers to a customer's AI questionnaire. |
| `/frameworks`, `/frameworks/{key}` | Your records mapped to ISO/IEC 42001, the NIST AI RMF and the GDPR, as JSON or CSV. |
| `/evidence` | Record runtime decisions in the ledger. |
| `/otlp/v1/traces` | Receive OpenTelemetry traces as evidence. |
| `/systems/{id}/monitoring` | The post-market monitoring report and favourable outcomes. |
| `/systems/{id}/audit-pack` | A signed zip of everything Annexa holds about a system, for auditors. |
| `/audit-packs/verify` | Check an audit pack's files, signature, key and evidence chain. |
| `/systems/{id}/ledger/verify` | Verify a system's evidence chain and checkpoints. |
| `/incidents` | Article 73 serious incidents. |
| `/screenings` | Screen a description without adding it to the register. |
| `/ask-the-act` | Ask the Act, streamed as server-sent events with citations. |
| `/regulation/watch` | The watched AI Act sources and what changed on them. |
| `/regulation/search` | Search the ingested Act text. |
| `/audit-events` | The audit log. |
| `/webhooks/ci/{tenant_id}` | Receive signed AI-BOMs from CI. |
