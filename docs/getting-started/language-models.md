# Language models

Annexa works without a language model. Connect one to get:

- **LLM screening**, which reads descriptions far better than keyword patterns (see the [results](../concepts/how-annexa-works.md#how-good-is-screening));
- **Ask the Act**, which answers questions about the regulation and cites the articles it used.

A model only proposes. Every classification still needs a person's approval.

## OpenRouter

One key gives you models from many vendors. In `.env`:

```bash
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-...
OPENROUTER_MODEL=google/gemini-2.5-flash
OPENROUTER_EMBEDDING_MODEL=openai/text-embedding-3-small
```

## Other providers

=== "Anthropic"

    ```bash
    LLM_PROVIDER=anthropic
    ANTHROPIC_API_KEY=...
    ANTHROPIC_MODEL=claude-haiku-5-5
    ```

=== "Gemini"

    ```bash
    LLM_PROVIDER=gemini
    GEMINI_API_KEY=...
    ```

=== "OpenAI-compatible"

    Works with OpenAI, vLLM, Ollama and other servers that speak the OpenAI API.

    ```bash
    LLM_PROVIDER=openai_compatible
    OPENAI_BASE_URL=http://host.docker.internal:11434/v1
    OPENAI_API_KEY=...
    OPENAI_MODEL=llama3.1
    ```

Embeddings use the same provider by default (`EMBEDDING_PROVIDER=auto`). Anthropic has no embedding API, so with `LLM_PROVIDER=anthropic` set `EMBEDDING_PROVIDER` to `openrouter`, `gemini` or `openai_compatible` and add that provider's key, or Ask the Act stays off. See `.env.example` for every setting.

## Apply and check

```bash
docker compose up -d
docker compose exec api annexa-admin doctor
```

`doctor` calls the database, Redis, the language model and the embedding model, and reports each one.

## Load the AI Act for Ask the Act

```bash
docker compose exec api annexa-admin ingest-act
```

This downloads the regulation from EUR-Lex, splits it by article and stores the embeddings. If EUR-Lex shows a bot check, the command falls back to the Publications Office and, failing that, explains how to load a copy you saved from your browser.

## Choose the screening mode

`SCREENING_MODE` decides which classifier runs:

| Value | Behaviour |
| --- | --- |
| `auto` | LLM when a provider is set, otherwise keywords. The default. |
| `llm` | Always the LLM. |
| `keyword` | Always keywords, even with a provider set. |

If the model can't be reached, screening falls back to keywords and says so in the justification.

## Measure your model

Before you rely on a model, run the evaluation sets against it:

```bash
docker compose exec api annexa-admin eval --llm
docker compose exec api annexa-admin eval --llm --dataset evals/datasets/holdout_use_cases.yaml
docker compose exec api annexa-admin eval --llm --dataset evals/datasets/transparency_cases.yaml
```

Add cases from your own sector to a new YAML file in the same format and run it the same way.
