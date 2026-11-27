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
| Keyword | 60/60 | 8/20, 12 under-classified |
| LLM | `annexa-admin eval --llm` | `annexa-admin eval --llm --dataset evals/datasets/holdout_use_cases.yaml` |

## Consequences

Keyword screening is a fallback, not a classifier to rely on. Every screening result is a proposal that a person must approve.
