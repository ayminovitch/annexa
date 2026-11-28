import itertools
import os
import uuid

from locust import HttpUser, between, task

API_KEY = os.environ.get("ANNEXA_API_KEY", "")
SYSTEM_IDS = [s for s in os.environ.get("ANNEXA_SYSTEM_IDS", "").split(",") if s]
_counter = itertools.count()


class EvidenceWriter(HttpUser):
    weight = 3
    wait_time = between(0.05, 0.2)

    def on_start(self) -> None:
        self.client.headers.update({"Authorization": f"Bearer {API_KEY}"})

    @task
    def record_decision(self) -> None:
        n = next(_counter)
        system_id = SYSTEM_IDS[n % len(SYSTEM_IDS)]
        self.client.post(
            "/evidence",
            name="POST /evidence",
            headers={"Idempotency-Key": f"load-{uuid.uuid4()}"},
            json={
                "system_id": system_id,
                "model": "gpt-4.1-mini",
                "model_version": "2026-05",
                "latency_ms": 180,
                "tokens_used": 420,
                "decision_outcome": "shortlisted" if n % 3 else "rejected",
                "human_override": n % 11 == 0,
                "payload": {"case": f"c-{n}", "score": 0.7},
            },
        )


class ComplianceReader(HttpUser):
    weight = 1
    wait_time = between(0.2, 1.0)

    def on_start(self) -> None:
        self.client.headers.update({"Authorization": f"Bearer {API_KEY}"})

    @task(4)
    def list_systems(self) -> None:
        self.client.get("/systems?limit=50", name="GET /systems")

    @task(3)
    def obligations(self) -> None:
        system_id = SYSTEM_IDS[next(_counter) % len(SYSTEM_IDS)]
        self.client.get(f"/systems/{system_id}/obligations", name="GET /systems/{id}/obligations")

    @task(1)
    def verify_ledger(self) -> None:
        system_id = SYSTEM_IDS[next(_counter) % len(SYSTEM_IDS)]
        self.client.get(
            f"/systems/{system_id}/ledger/verify", name="GET /systems/{id}/ledger/verify"
        )
