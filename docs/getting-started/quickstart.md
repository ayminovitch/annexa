# Quickstart

Run Annexa on your machine with a sample organisation, then sign in to the console.

## What you need

- [Docker](https://docs.docker.com/get-docker/) with Docker Compose.
- Git.
- About 2 GB of free memory.

You don't need an AI provider account to start. Without one, Annexa screens systems with keyword patterns; you can [connect a language model](language-models.md) later.

## 1. Get the code

```bash
git clone https://github.com/ayminovitch/annexa.git
cd annexa
cp .env.example .env
```

## 2. Start the stack

```bash
docker compose up -d --build
```

This starts PostgreSQL with pgvector, Redis, the API and console, a background worker and a scheduler. Database migrations run on start. The first build takes a few minutes.

Check that everything is up:

```bash
docker compose ps
curl http://localhost:8000/health/ready
```

## 3. Load the sample organisation

```bash
docker compose exec api annexa-admin seed-demo
```

The command creates *NordHR GmbH* with four AI systems, signed evidence, Article 50 answers for its chatbot, a drift event and an open incident, then prints the accounts and their shared password:

| Account | Role | Use it to |
| --- | --- | --- |
| Owner | `owner` | See everything, including settings and members. |
| Compliance officer | `compliance_officer` | Review and approve classifications. |
| Engineer | `engineer` | Add systems and send evidence. |
| Auditor | `auditor` | Look at everything without changing anything. |

Pass `--password` to choose the password instead of getting a random one.

## 4. Sign in

Open <http://localhost:8000/console> and sign in with one of the accounts. The sign-in page counts down to the next date in the AI Act.

You land on [Home](../guides/home.md), a deck of the tasks that need you. **Systems** opens the register: the heading shows your next deadline, and each row shows a system's risk tier and state. Open a system to see its assessment, obligations, Article 50 status, evidence and incidents.

![A system page in the console](../images/console-system.png)

## Start from an empty organisation instead

```bash
docker compose exec api annexa-admin bootstrap --tenant "Acme GmbH" --email you@acme.example
```

You'll be asked for a password. The command also prints the organisation id and a webhook secret for [drift checks in CI](../ci-integration.md). Copy the secret now; it is shown once.

## Next

- [Add your first system](first-system.md) and take it from description to obligations.
- [Connect a language model](language-models.md) for better screening and for *Ask the Act*.
- Running it for real? Read [Operations](../operations.md) for secrets, backups and key rotation.
