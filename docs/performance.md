# Performance

Measured on 28 November 2026 with the Locust scenario in `tests/load/locustfile.py`. These are numbers from one small machine, so read them as a floor and a shape, not as capacity planning.

## Setup

- One VM with 2 vCPUs and 8 GiB of RAM running everything: Uvicorn with 2 workers, PostgreSQL 16 with pgvector, Redis and the Locust load generator.
- Development settings with logging at WARNING. No TLS, no load balancer.
- One organisation, three approved systems. Writers spread evidence across the three systems.
- Each writer posts a decision with a fresh `Idempotency-Key`. Readers list systems, read obligations and verify a ledger.
- Traffic mix: three evidence writers for every reader.

## Results

| Load | Requests/s | Evidence writes/s | `POST /evidence` p50 / p95 / p99 | Errors |
| --- | --- | --- | --- | --- |
| 10 users | 51 | 47 | 16 / 49 / 150 ms | 0 |
| 40 users | 120 | 107 | 120 / 350 / 460 ms | 0 |

At 40 users the machine was CPU-bound: Locust, both API workers and PostgreSQL were competing for two cores. Latency grows with queueing rather than with errors; no request failed in either run.

`GET /systems/{id}/ledger/verify` took 110 to 150 ms at the median with about 2,000 to 3,000 entries per system. Verification re-hashes the retained chain, so its cost grows linearly with the number of entries since the last purge. Signed checkpoints and the retention job keep that window bounded.

## What limits throughput

- **Per-system ordering.** Evidence for one system is appended under a PostgreSQL advisory lock so the hash chain stays linear. Writes to different systems run in parallel; writes to the same system are serialised. A single very busy system is bounded by one lock holder at a time, which is roughly the 10-users latency above multiplied by the queue depth.
- **CPU per request.** Each write canonicalises JSON, hashes it and runs two short transactions. On Fargate, the API autoscales on CPU, and adding tasks scales writes for many systems almost linearly until PostgreSQL becomes the bottleneck.
- **Database connections.** Each API worker keeps a pool of `DATABASE_POOL_SIZE` connections (10 by default). Size `max_connections` on RDS for tasks × workers × pool size, or put RDS Proxy in front.

## Reproduce

```bash
annexa-admin seed-demo --password demo-password-2026
export ANNEXA_API_KEY=...        # a key with evidence:write, evidence:read and systems:read
export ANNEXA_SYSTEM_IDS=id1,id2,id3
uv run --with locust locust -f tests/load/locustfile.py --headless \
  -u 40 -r 10 -t 60s --host http://127.0.0.1:8000
```
