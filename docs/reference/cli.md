# Command line

`annexa-admin` runs inside the API container. With Docker Compose, prefix each command with `docker compose exec api`.

```bash
docker compose exec api annexa-admin --help
```

| Command | What it does |
| --- | --- |
| `bootstrap --tenant NAME --email EMAIL` | Create an organisation and its owner. Prompts for the password, and prints the organisation id and the CI webhook secret once. |
| `seed-demo [--password PASSWORD]` | Create *NordHR GmbH* with sample systems, evidence, Article 50 answers, a drift event and an incident, and print the sign-in details. |
| `reset-demo [--password PASSWORD]` | Delete *NordHR GmbH* if it exists and create it again, so a public demo starts fresh with current dates. |
| `db-init` | Create the pgvector extension and the restricted application database role. Needed once on a new database you manage yourself. |
| `ingest-act [--source PATH_OR_URL]` | Download the AI Act, split it by article, embed it and store it for Ask the Act. Pass a saved HTML file if EUR-Lex blocks the download. |
| `eval [--llm] [--dataset PATH]` | Run a classification test set and print accuracy, under-classifications and misses. Exits 1 below the threshold. |
| `doctor` | Check the database, Redis, language model, embeddings and regulation index live. |
| `openapi [--output PATH]` | Write the HTTP API's OpenAPI document as JSON. |
| `watch-regulation` | Check the watched AI Act sources now and queue `regulation.changed` notifications for any that changed. |
| `run-jobs [--only JOB]` | Run the scheduled background jobs once, for hosts without the worker and scheduler: `outbox`, `checkpoints`, `monitoring`, `regulation`, `retention` and `deliveries`. Repeat `--only` to pick some. See [Host a free demo](../free-hosting.md). |
| `verify-pack PATH [--server URL] [--public-key KEY]` | Check an audit pack offline: file digests, the manifest signature and the evidence chain with its signed checkpoints. With `--server` or `--public-key`, also check that the pack was signed with a trusted key. Exits 1 if anything fails. |
| `c2pa-test-certificate [--organisation NAME] [--directory DIR]` | Write a self-issued C2PA certificate chain and key for trying content credentials, and print the settings to use. Not trusted by verifiers; use a real certificate in production. |

## Scanner

`annexa-scan` is a separate package for finding AI components in code.

| Command | What it does |
| --- | --- |
| `annexa-scan scan PATH` | List AI libraries and model identifiers with their first location. |
| `annexa-scan scan PATH -f cyclonedx -o FILE` | Write a CycloneDX 1.6 AI-BOM. |
| `annexa-scan scan PATH --fail-on-findings` | Exit 1 if anything is found. |
| `annexa-scan report PATH` | Send a signed AI-BOM to Annexa from CI. |
