# Host a free demo

Run a public Annexa demo without paying for servers and without a credit card. The pieces:

| Part | Service | What runs there |
| --- | --- | --- |
| Web app | [Render](https://render.com) free web service | The console and API, from `render.yaml` |
| Database | [Neon](https://neon.com) free plan | PostgreSQL with pgvector |
| Redis | [Upstash](https://upstash.com) free plan | Sign-in sessions and rate limits |
| Scheduled jobs | GitHub Actions | Notifications, checkpoints, monitoring, regulation watch and a nightly demo reset, from `.github/workflows/hosted-jobs.yml` |

The free web service sleeps after 15 minutes without visitors, and the first visit after that takes up to a minute while it wakes. That's fine for a demo. For real use, follow [Operations](operations.md) instead.

## 1. Create the database on Neon

1. Create a Neon project in an EU region, for example AWS Frankfurt.
2. On the project dashboard, click **Connect**, turn **Connection pooling** off, and copy the connection string. It looks like `postgresql://neondb_owner:...@ep-....eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`. This is the owner connection; Annexa accepts it as it is.

## 2. Create the restricted application role

Annexa's tenant isolation relies on the app connecting as a role that row-level security applies to. From a clone of the repository, with [uv](https://docs.astral.sh/uv/) installed:

```bash
export MIGRATION_DATABASE_URL='postgresql://neondb_owner:...@ep-....neon.tech/neondb?sslmode=require'
export APP_DB_PASSWORD=$(openssl rand -hex 24)
echo "$APP_DB_PASSWORD"
uv run annexa-admin db-init
```

Keep the printed password. The application's connection string is the owner one with the user and password swapped:

```text
postgresql://annexa_app:<APP_DB_PASSWORD>@ep-....neon.tech/neondb?sslmode=require
```

## 3. Create Redis on Upstash

Create a Redis database in an EU region and copy its `rediss://` connection URL.

## 4. Generate the secret keys

```bash
openssl rand -hex 32
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

These are `JWT_SECRET`, `SECRET_ENCRYPTION_KEY` and `LEDGER_SIGNING_KEY`. The web app and the scheduled jobs must use the same three values.

## 5. Deploy the web app on Render

1. In Render, choose **New**, then **Blueprint**, and connect your GitHub repository. Render reads `render.yaml`.
2. Fill in the values it asks for:

    | Variable | Value |
    | --- | --- |
    | `DATABASE_URL` | The `annexa_app` connection string from step 2 |
    | `MIGRATION_DATABASE_URL` | The owner connection string from step 1 |
    | `REDIS_URL` | The Upstash URL |
    | `JWT_SECRET`, `SECRET_ENCRYPTION_KEY`, `LEDGER_SIGNING_KEY` | The keys from step 4 |
    | `PUBLIC_URL` | Leave as `https://example.com` for now |

3. Deploy. Every start runs the database migrations first, then the web app.
4. Copy the service's address, for example `https://annexa-xyz.onrender.com`, set it as `PUBLIC_URL`, and save. Render redeploys.

`/health/live` should now answer, and `/console` shows the sign-in page.

## 6. Turn on the scheduled jobs and create the demo

In your GitHub repository's settings:

1. Under **Environments**, create an environment named `hosted` with these secrets: `DATABASE_URL` (the `annexa_app` one), `REDIS_URL`, `JWT_SECRET`, `SECRET_ENCRYPTION_KEY`, `LEDGER_SIGNING_KEY`, and `DEMO_PASSWORD` (any long password for the demo accounts).
2. Under **Secrets and variables**, **Actions**, **Variables**, add `ANNEXA_HOSTED_JOBS` = `true`, `ANNEXA_URL` = your Render address, and `ANNEXA_RESET_DEMO` = `true` to reset the demo every night.
3. Under **Actions**, open **Hosted jobs**, click **Run workflow**, tick **Delete the demo organisation and create it again**, and run it. This creates *NordHR GmbH* with its sample systems.

The sign-in page now has **Explore the demo**, which signs visitors in as the compliance officer, so they can try every feature. Every 30 minutes the workflow sends queued notifications and signs evidence checkpoints; every night at 03:40 UTC it runs every job and, with `ANNEXA_RESET_DEMO`, rebuilds the demo so visitors always see fresh dates.

## 7. Optional: Ask the Act

Ask the Act needs a language model and embeddings. In Render, set `LLM_PROVIDER` and its key, for example `LLM_PROVIDER=openrouter` and `OPENROUTER_API_KEY` (see [Language models](getting-started/language-models.md)). Then load the Act once from your computer with the same settings:

```bash
DATABASE_URL='postgresql://annexa_app:...' LLM_PROVIDER=openrouter OPENROUTER_API_KEY=... \
  uv run annexa-admin ingest-act
```

## Limits

- Neon's free plan scales the database to zero when idle, so the first query after a pause is slower.
- GitHub runs scheduled workflows on a best-effort basis; a run can start late.
- Notifications wait up to 30 minutes for the next scheduled run, instead of seconds with the worker.
- Free plans change. Check each provider's current limits before relying on them.
