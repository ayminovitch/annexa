# ADR 0001: Deterministic core, probabilistic edge

- Status: Accepted
- Date: 2026-11-27

## Context

EU AI Act tooling tends to fail in two ways. Questionnaires drift away from the code they describe, and LLM-only "AI Act checkers" invent deadlines and leave no audit trail. The Act itself keeps moving: the Digital Omnibus on AI, published in July 2026, moved the stand-alone high-risk deadline to 2 December 2027 and the Annex I deadline to 2 August 2028.

## Decision

Rules decide. Models propose. People approve.

- Discovery (`annexa-scanner`) is static AST analysis. It never executes the scanned code and emits a CycloneDX 1.6 AI-BOM.
- Screening sits behind a `UseCaseClassifier` port. A keyword classifier is always available; an LLM classifier with structured output is used when a provider is configured and falls back to keywords on failure. Either way the result is a proposal.
- Every proposal is stored as a pending assessment. Only a user with `systems:approve` can turn it into a classification, and overrides are recorded.
- Obligations and dates come from versioned YAML rule packs validated by Pydantic and evaluated by pure functions. No model is involved.
- Ask-the-Act answers only from retrieved passages of the ingested Act and cites them.

## Consequences

- A legal change is a reviewed rule pack diff plus regression evals, not a code change.
- Screening quality is measured, not assumed. See ADR 0004.
- The extra structure (ports, import-linter contracts, rule pack schema) costs more upfront than prompting a model directly.
