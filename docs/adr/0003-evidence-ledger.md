# ADR 0003: Hash-chained evidence ledger

- Status: Accepted
- Date: 2026-11-27

## Context

Post-market monitoring (Article 72) and deployer log keeping (Article 26) need records that an auditor can trust were not edited after the fact.

## Decision

- Each system has its own chain. An entry's hash covers its fields, the SHA-256 of its canonical JSON payload and the previous entry's hash.
- Writes take a transaction-scoped advisory lock per system, so concurrent writers cannot fork the chain, including on the first entry.
- `Idempotency-Key` is required. A replay with the same body returns the original entry (200); the same key with a different body is rejected (409).
- Payloads are stored, already redacted by the SDK, so an auditor can see what was hashed.
- Verification streams the chain in pages and returns a Merkle root built with leaf and node domain separation.

## Consequences

- Tampering with any field or payload is detected at the first broken entry.
- Someone with database owner rights could still rewrite the whole chain and recompute every hash. Anchoring roots externally (signing with a KMS key or an RFC 3161 timestamp) is the next step and is tracked on the roadmap.
