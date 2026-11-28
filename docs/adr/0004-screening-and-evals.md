# ADR 0004: Screening is measured on data it was not tuned on

- Status: Accepted
- Date: 2026-11-27

## Context

The first classifier was substring matching, and its 12-case eval was written to match its own keywords. It scored 100% and meant nothing: "Example chatbot" came out high-risk because `exam` matched `example`.

## Decision

- Two datasets. `golden_use_cases.yaml` (60 cases) is a regression set; patterns were refined against it, so it guards against regressions and is not a quality claim. `holdout_use_cases.yaml` (20 cases) was written afterwards and is never used for tuning.
- The eval reports under-classification separately, because predicting a less severe tier than the truth is the costly error.
- The keyword classifier uses word-boundary patterns grouped by Article 5, Annex I, Annex III, Article 50 and GPAI. When nothing matches, it says so and returns a low confidence.
- When an LLM provider is configured, screening uses the LLM by default.

## Results on 27 November 2026

| Classifier | Regression set | Holdout |
| --- | --- | --- |
| Keyword | 60/60 | 8/20, 12 under-classified (9/20 after the Article 50(1) follow-up) |
| LLM (`google/gemini-2.5-flash` via OpenRouter) | 57/60, 1 under-classified | 19/20, 1 under-classified |

The LLM's misses: X10 and T05, conversational assistants rated minimal risk instead of carrying the Article 50(1) disclosure duty; H12, stadium biometric identification rated prohibited instead of high-risk; M14, card fraud detection rated high-risk although Annex III point 5(b) excludes fraud detection. Under-calling Article 50(1) is the one systematic pattern. The holdout set stays untouched by prompt tuning; fixes for misses like this go into the prompt and get checked against new cases.

## Article 50(1) follow-up, 28 November 2026

The screening prompt now states that any system conversing with people by text or voice is at least `transparency_risk` unless a higher tier applies, and the keyword patterns cover chat widgets, voice and phone agents, receptionists and concierges. The new set `transparency_cases.yaml` (18 cases: 12 conversational systems, 3 where a conversation feeds a high-risk or prohibited use, 3 non-conversational controls) was written after the change and is the check for it. The keyword change also fixes holdout case X10, so the keyword holdout score moves from 8/20 to 9/20 and is no longer a clean measurement for that case. The same caveat applies to the LLM on X10.

| Classifier | Regression set | Holdout | Conversational set |
| --- | --- | --- | --- |
| Keyword | 60/60 | 9/20, 11 under-classified | 15/18 |
| LLM (`google/gemini-2.5-flash` via OpenRouter) | 56/60, 0 under-classified | 20/20 | 18/18 |

The Article 50(1) misses are gone and nothing is under-classified on any set. The regression set drops one case net: H12 and M14 remain, and two new over-calls appear, T07 (in-store emotion measurement for shoppers, prohibited instead of Article 50(3)) and I04 (speech assistant in a children's toy, prohibited instead of a high-risk product). Both lean toward the more protective tier, which the prompt asks for when information is missing. Single runs vary, so a one-case difference is within noise.

## Consequences

Keyword screening is a fallback, not a classifier to rely on. Every screening result is a proposal that a person must approve.
