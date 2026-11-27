# ADR 0001: Deterministic Core, Probabilistic Edge

- **Status:** Accepted
- **Date:** 2026-11-27

## Context
EU AI Act compliance tools often fail in two ways:
1. Static questionnaires quickly diverge from actual codebases.
2. Pure LLM "AI Act checkers" hallucinate legal deadlines and lack auditability.

Additionally, Regulation (EU) 2024/1689 was amended by the 2026 AI Omnibus
(shifting high-risk deadlines), requiring rule updates without redeploying
code logic.

## Decision
We adopt a **Deterministic Core, Probabilistic Edge** architecture:
- **Discovery (`annexa-scanner`):** Deterministic Python AST analysis emits
  CycloneDX 1.6 AI-BOMs without executing untrusted code.
- **Probabilistic Edge (`regulation`, `assessment`):** LLMs retrieve legal
  passages (`pgvector`) and draft preliminary classifications inside a
  LangGraph state machine that always pauses (`interrupt_before=["human_review"]`)
  for explicit human sign-off.
- **Deterministic Core (`rules`):** Legal deadlines and obligations live in
  versioned YAML rulepacks validated by Pydantic v2 and evaluated via pure
  functions.
- **Tamper-Evident Evidence (`annexa-sdk`, `evidence`):** Runtime LLM telemetry
  passes through a PII redaction pipeline (Chain of Responsibility) and is
  appended to a per-system SHA-256 hash-chained PostgreSQL ledger with Merkle roots.

## Consequences
- **Positive:** Legal changes require updating a YAML pack and running regression
  evals rather than rewriting Python control flow; every obligation traces back
  to a cited article and human-approved state.
- **Trade-off:** Maintaining explicit hexagonal boundaries (`import-linter`),
  separate YAML schemas, and golden eval datasets adds upfront structure compared
  to prompting an LLM directly.