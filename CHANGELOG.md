# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Home: the console opens on a deck of the tasks that need you, built from the records (reviews, drafts to screen, stale systems, Article 50 gaps, supplier questionnaires, missing evidence, monitoring alerts, serious incidents, AI literacy, regulation changes and rule-pack dates within three weeks). Cards are sorted late, due and later, filtered by what your role can do, and say why they matter and how many readiness points they add. Act with **E**, snooze to Monday with **S**, or hand a card to a colleague with **H** (recorded as `task.assigned`). A daily goal ring (`HOME_DAILY_GOAL`), the road to the next deadline through Registered, Classified, Evidenced and Audit-ready, and eight weeks of team momentum from the audit log. Migration `0012`.
- Slack approvals: a `slack_app` notification target posts with a bot token, and `assessment.requested` messages get **Approve as proposed** and **Send back** buttons. Each opens a dialog for the reason, then records the decision under the Annexa account whose e-mail matches the Slack user, with the same permissions and four-eyes rule as the console, and updates the message. Requests to `/integrations/slack/{target_id}/interactions` are checked against the app's signing secret. Migration `0011`.
- Tickets: notification targets can open issues in GitHub Issues, Jira or Linear for any event, with a link back to the system. Tokens are passed as `secrets`, encrypted with `SECRET_ENCRYPTION_KEY`, and never returned (`has_secrets` instead). Jira and GitHub take `options` such as the project key and labels. Migration `0010`.
- Regulation watch: a daily check of the AI Act's official sources (EUR-Lex, the AI Act Service Desk's resources and FAQ, the Commission's policy page and CEN-CENELEC) that stores the changed lines, flags recent changes on the register page, lists them under **Regulation watch** and at `GET /regulation/watch`, and sends a new `regulation.changed` notification to every organisation that subscribes. Sources live in `catalog/regulation_sources.yaml` (`REGULATION_SOURCES_PATH`). Adds `annexa-admin watch-regulation` and migration `0009`.
- Framework mapping: the organisation's records mapped to the 38 Annex A controls of ISO/IEC 42001, the 19 categories of the NIST AI RMF and nine GDPR articles, with live statuses (evidenced, partly evidenced, gap, not applicable or outside Annexa), the related AI Act articles, and a CSV export to start a Statement of Applicability. New **Frameworks** tab, API under `/frameworks`, and a replaceable mapping in `catalog/frameworks.yaml` (`FRAMEWORKS_PATH`).
- Signed audit packs: one zip per system with the register entry, decisions, obligations, Annex VIII data, PDF and Markdown drafts, Article 50 and supplier answers, the monitoring report, incidents, audit events and every evidence entry with its signed checkpoints. A manifest of SHA-256 digests is signed with the ledger key and ships with `SHA256SUMS` and the public key, so a pack checks with `sha256sum` and `openssl`. Download from the system page or `GET /systems/{id}/audit-pack`; check one in the console, through `POST /audit-packs/verify`, or offline with `annexa-admin verify-pack`, which also rebuilds the evidence chain. Each download is recorded as `audit_pack.generated`.
- Mark generated content (Article 50(2)): `POST /transparency/mark-media` and a console form add an IPTC digital source type to JPEG and PNG files and, with `C2PA_SIGNING_CERT` and `C2PA_SIGNING_KEY` set, signed C2PA content credentials to images, video and audio. Files are processed in memory and not stored. `annexa-admin c2pa-test-certificate` writes a self-issued pair for trying it out, and the SDK gains `AnnexaClient.mark_media`.
- `<ai-disclosure>`, a dependency-free web component in `packages/annexa-disclosure` and served at `/static/ai-disclosure.js`, that shows the Article 50 wording in chat widgets and beside generated content in four languages, plus `disclosureText()` for server-side use.
- Post-market monitoring: OTLP/HTTP JSON trace ingestion at `/otlp/v1/traces` maps `gen_ai.*` and `annexa.*` spans to evidence entries, by `annexa.system_id` or `service.name`, with server-side redaction and OTLP partial-success responses. A 12-week report per system with alerts for silence, rising overrides, outcome shifts, slower responses and group disparity under the four-fifths rule, a daily check that sends `monitoring.alert` when alerts change, and a console section. API under `/systems/{id}/monitoring`, and migration `0008`, which adds an evidence index concurrently.
- AI literacy (Article 4): starter modules, custom modules assigned by group with renewal periods and retraining, people imported from pasted spreadsheet rows, personal hashed links where people read and confirm modules without an account, completions recorded from other systems, coverage by module, CSV export, audit events and organisation export. Literacy coverage feeds questionnaire answers and the trust page. New **AI literacy** tab, API under `/literacy`, and migration `0007`.
- Trust page: an opt-in public page at `/trust/{address}` (and `/feed.json`) listing the approved systems an organisation chooses, with public summaries, risk tier, supplier and Article 50 status, and how it governs AI. Only compliance officers and owners can publish. Draft answers to customer AI due-diligence questionnaires from the register, with gaps marked, optional rewording by the configured model, and Word or CSV download. New **Trust** tab, API under `/trust-page` and `/trust/answers`, and migration `0006`.
- AI you buy: a catalogue of 14 common AI tools that pre-fills a register entry and its supplier, a supplier record per system, and a questionnaire suppliers answer through a hashed, single-use 30-day link. Questions follow the approved risk tier, missing answers and yearly reviews are flagged, answers are audited with the supplier as actor and included in the organisation export, and a `supplier.responded` notification is sent. New **Suppliers** tab, API under `/catalog/ai-tools`, `/systems/from-catalog`, `/systems/{id}/supplier` and `/suppliers`, and migration `0005`.
- `incident.opened` and `supplier.responded` can now be chosen as notification events. `incident.opened` was sent before but could only be received with `*`.
- Word and PDF downloads for the Annex IV, Article 27 FRIA and Article 50 drafts, with a metadata table, the gaps list, page numbers and a draft notice on every page. Use `?format=docx` or `?format=pdf` on `GET /systems/{id}/documents/{type}`.
- Annex VIII registration data as a Word document with `?format=docx`.
- The console's system page offers every draft as Word, PDF or Markdown.
- Article 50 toolkit: a transparency questionnaire per system with duty-by-duty findings, disclosure wording in four languages, a chatbot disclosure checker and a C2PA and IPTC marking inspector for generated files. API: `GET` and `PUT /systems/{id}/transparency`, `GET /systems/{id}/transparency/notices`, `POST /transparency/check-disclosure` and `POST /transparency/inspect-media`. Answers are versioned, audited and included in the organisation export.
- `evals/datasets/transparency_cases.yaml` with 18 cases for conversational systems.
- A documentation site built with MkDocs Material and published to GitHub Pages: quickstart, a first-system walk-through, guides for compliance officers, engineers and auditors, an Article 50 guide, and API, command-line, roles and configuration references.
- `annexa-admin openapi` writes the API's OpenAPI document.
- A guided first run on the console's register page that tracks six steps from the first system to inviting the team, links to the next one, and can be hidden.
- A one-click public demo: with `DEMO_LOGIN_EMAIL` set to an auditor account, the sign-in page offers **Explore the demo**. The demo account can't change its password or two-step sign-in.
- `seed-demo` adds an auditor account and Article 50 answers for the sample chatbot.

### Changed

- Copyright and authorship are recorded throughout: a NOTICE file, the copyright line in LICENSE, author details in every package, and author labels on the container image.
- A new console design: a dark blue sidebar with every section and its pages replaces the top tabs, colours follow the EU flag (deep blue for actions, gold for highlights), the register's next deadline and timeline sit in a dark panel like Home's road card, and every page uses the same white panels, status pills, toasts and larger form controls. Long system pages get a section bar that stays at the top, and the sign-in page counts down to the next AI Act date. Dropdowns match the other fields, the **Suppliers** page shows the tool catalogue as cards you can add with one click, and **Ask the Act** suggests common questions to start from.
- The console's menu is now Home, Systems (register, reviews, incidents), People (AI literacy, suppliers), Reports (frameworks, trust page, regulation watch, audit log), Ask the Act and Settings, in the sidebar. The register moved from `/console` to `/console/systems`.
- Recent regulation changes show as cards on Home instead of a notice on the register.
- The **Check a pack** page now shows the console menu.
- The register's heading says there are no deadlines yet, instead of none upcoming, until a classification is approved.
- The README no longer describes webhook notifications as signed; they carry `X-Annexa-Event` and `Idempotency-Key` headers.
- Screening treats chatbots, voice agents and other conversational systems as at least Article 50(1) transparency risk, in both the LLM prompt and the keyword patterns. With `google/gemini-2.5-flash`: 18/18 on the new set, 20/20 on the held-out set and 56/60 on the regression set, with no under-classification on any of them.

## [0.3.1] - 2026-11-28

### Fixed

- `ingest-act` falls back to the Publications Office when EUR-Lex serves a bot check, and explains how to load a saved copy.
- `eval` finds its regression dataset when Annexa runs from the container image.
- `doctor` reports an empty regulation index as a failure.
- Terraform uses `enable_deletion_protection` on the load balancer.
- The runtime image moves to Debian trixie, applies security updates and drops pip.

### Changed

- The console's menu is now Home, Systems (register, reviews, incidents), People (AI literacy, suppliers), Reports (frameworks, trust page, regulation watch, audit log), Ask the Act and Settings, in the sidebar. The register moved from `/console` to `/console/systems`.
- Recent regulation changes show as cards on Home instead of a notice on the register.
- Published the LLM screening results: 57/60 on the regression set and 19/20 on the held-out set with `google/gemini-2.5-flash`.

## [0.3.0] - 2026-11-28

### Added

- Home: the console opens on a deck of the tasks that need you, built from the records (reviews, drafts to screen, stale systems, Article 50 gaps, supplier questionnaires, missing evidence, monitoring alerts, serious incidents, AI literacy, regulation changes and rule-pack dates within three weeks). Cards are sorted late, due and later, filtered by what your role can do, and say why they matter and how many readiness points they add. Act with **E**, snooze to Monday with **S**, or hand a card to a colleague with **H** (recorded as `task.assigned`). A daily goal ring (`HOME_DAILY_GOAL`), the road to the next deadline through Registered, Classified, Evidenced and Audit-ready, and eight weeks of team momentum from the audit log. Migration `0012`.
- Web console at `/console`: register with deadline timeline, system pages, review queue, incidents, Ask the Act, audit log and settings.
- Rotating refresh tokens with reuse detection, logout, password reset by e-mail and password change.
- TOTP two-step sign-in with recovery codes and QR enrolment.
- Per-organisation OIDC single sign-on with PKCE, nonce checks and just-in-time provisioning.
- Append-only audit log of every state change, with actor, IP and request id.
- GDPR tooling: user erasure, organisation export as NDJSON and organisation deletion.
- Ed25519-signed ledger checkpoints, a public key endpoint, key rotation and checkpoint-aware retention.
- Article 6(3) exemption workflow, Article 73 serious incidents with reporting deadlines, Annex VIII registration export and rule pack impact.
- Rule pack `2026.3.0` with the Article 6(4) documentation duty and Article 73 incident reporting.
- OpenRouter and Anthropic providers, separate embedding providers, and `annexa-admin doctor`.
- Prometheus metrics with alert rules, optional OpenTelemetry tracing and Sentry.
- Scanner support for JavaScript, TypeScript, Jupyter notebooks and model identifiers, and a GitHub Action.
- `annexa-admin seed-demo` and `annexa-admin db-init`.
- Terraform for AWS (ECS Fargate, RDS, ElastiCache, ALB, Secrets Manager).
- Release workflow with multi-arch images, cosign signatures, provenance, SBOM and AI-BOM; Bandit, Trivy, CodeQL and Dependabot.
- Locust load test and published results.

### Changed

- The console's menu is now Home, Systems (register, reviews, incidents), People (AI literacy, suppliers), Reports (frameworks, trust page, regulation watch, audit log), Ask the Act and Settings, in the sidebar. The register moved from `/console` to `/console/systems`.
- Recent regulation changes show as cards on Home instead of a notice on the register.
- `POST /auth/token` returns a refresh token, or an MFA challenge when two-step sign-in is on.
- Access tokens are re-validated against the user on every request, so deactivation and erasure take effect immediately.
- The audit log needs the new `audit:read` permission, held by owners, admins, compliance officers and auditors.
- Ledger verification reports `first_sequence`, `checkpoints_verified` and `checkpoint_failures`.
- Empty environment variables fall back to defaults.

## [0.2.0] - 2026-11-27

### Added

- Home: the console opens on a deck of the tasks that need you, built from the records (reviews, drafts to screen, stale systems, Article 50 gaps, supplier questionnaires, missing evidence, monitoring alerts, serious incidents, AI literacy, regulation changes and rule-pack dates within three weeks). Cards are sorted late, due and later, filtered by what your role can do, and say why they matter and how many readiness points they add. Act with **E**, snooze to Monday with **S**, or hand a card to a colleague with **H** (recorded as `task.assigned`). A daily goal ring (`HOME_DAILY_GOAL`), the road to the next deadline through Registered, Classified, Evidenced and Audit-ready, and eight weeks of team momentum from the audit log. Migration `0012`.
- Production-grade platform: tenant isolation with row-level security, transactional outbox, idempotent evidence ingestion, signed CI webhooks with drift detection, EUR-Lex ingestion and cited answers, persisted assessments with optional four-eyes approval, rule pack dates updated for the Digital Omnibus.
- Hardened container image, Compose stack and CI with migration round-trips, coverage and dependency audit.
- Redesigned demo dashboard.

## [0.1.0] - 2026-11-27

### Added

- Home: the console opens on a deck of the tasks that need you, built from the records (reviews, drafts to screen, stale systems, Article 50 gaps, supplier questionnaires, missing evidence, monitoring alerts, serious incidents, AI literacy, regulation changes and rule-pack dates within three weeks). Cards are sorted late, due and later, filtered by what your role can do, and say why they matter and how many readiness points they add. Act with **E**, snooze to Monday with **S**, or hand a card to a colleague with **H** (recorded as `task.assigned`). A daily goal ring (`HOME_DAILY_GOAL`), the road to the next deadline through Registered, Classified, Evidenced and Audit-ready, and eight weeks of team momentum from the audit log. Migration `0012`.
- First version: register of AI systems, keyword screening, rule pack, evidence ledger, scanner and SDK.

