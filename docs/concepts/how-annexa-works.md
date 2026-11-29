# How Annexa works

## Rules decide, models propose, people approve

Annexa separates three kinds of judgement ([ADR 0001](../adr/0001-deterministic-core-probabilistic-edge.md)):

- **Rules decide.** Obligations and dates come from a versioned YAML rule pack evaluated by plain code. The same system and the same pack always give the same answer.
- **Models propose.** Screening, by keywords or a language model, only suggests a risk tier and role, with a justification.
- **People approve.** A compliance officer accepts or corrects the proposal. Both the proposal and the decision are recorded with who made them and why.

## The life of a system

```mermaid
stateDiagram-v2
    direction LR
    [*] --> draft: added
    draft --> in_review: screened
    in_review --> approved: approved
    in_review --> draft: rejected
    approved --> stale: linked code changed
    stale --> in_review: screened again
    draft --> retired
    in_review --> retired
    approved --> retired
    stale --> retired
    retired --> [*]
```

Draft
:   Added to the register, not yet screened.

In review
:   Screened, waiting for a person to approve or reject the proposal. Listed under **Reviews**.

Approved
:   A person confirmed the risk tier and role. Obligations and documents are based on this decision.

Stale
:   A drift check found that the AI components in the system's repository changed since approval. The system needs another review.

Retired
:   No longer in use. Kept for the record. A system can be retired from any state.

When a new rule pack changes the obligations, approved systems keep their state, but the **Reviews** tab lists those decided under an older pack so you can check them.

## What Annexa keeps

The register
:   Each system's description, repository, risk tier, role and state, with optimistic locking so two people can't overwrite each other.

Assessments
:   Every screening proposal and every decision, with the reviewer, the note and the rule pack version.

The evidence ledger
:   Runtime decisions your systems send, with personal data redacted, chained by SHA-256 hashes and signed every hour. See [ADR 0003](../adr/0003-evidence-ledger.md).

The audit log
:   Every change anyone made, with the actor, IP address and request id.

Each organisation's data is isolated by PostgreSQL row-level security as well as by the application ([ADR 0002](../adr/0002-tenant-isolation.md)).

## How good is screening?

Screening quality is measured on test sets, and the numbers are published ([ADR 0004](../adr/0004-screening-and-evals.md)).

| Classifier | Regression set (60) | Held-out set (20) | Conversational set (18) |
| --- | --- | --- | --- |
| Keyword | 60/60 | 9/20 | 15/18 |
| LLM: `google/gemini-2.5-flash` | 56/60 | 20/20 | 18/18 |

The keyword patterns were written against the regression set, so their perfect score there means little; the held-out score is the honest one. Keyword screening is a fallback for when no model is connected.

The LLM's remaining misses all lean strict: it rated a few systems a tier more severe than expected, and none less severe. That is why every result is a proposal.
