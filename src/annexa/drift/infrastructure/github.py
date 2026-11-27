import hashlib
import hmac

import httpx

from annexa.drift.application.service import (
    AISystemStore,
    DriftAlertPublisher,
    DriftBaselineStore,
    GitHubReporter,
)
from annexa.drift.domain.bom import BomDiff, BomSnapshot
from annexa.inventory.domain.entities import AISystem
from annexa.shared.domain.exceptions import DomainError
from annexa.shared.domain.ids import SystemId, TenantId


class InvalidWebhookSignatureError(DomainError):
    def __init__(self) -> None:
        super().__init__(
            code="INVALID_WEBHOOK_SIGNATURE",
            title="Invalid Webhook Signature",
            detail="GitHub webhook signature verification failed.",
            status=401,
        )


class PayloadTooLargeError(DomainError):
    def __init__(self, max_bytes: int) -> None:
        super().__init__(
            code="PAYLOAD_TOO_LARGE",
            title="Payload Too Large",
            detail=f"Webhook payload exceeds {max_bytes} byte limit.",
            status=413,
        )


def verify_github_signature(
    payload: bytes, signature_256: str | None, secret: str
) -> bool:
    if not signature_256 or not signature_256.startswith("sha256=") or not secret:
        return False

    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    expected = f"sha256={digest}"
    return hmac.compare_digest(expected, signature_256)


class GitHubApiReporter(GitHubReporter):
    def __init__(self, token: str = "", timeout_seconds: float = 5.0) -> None:
        self._token = token
        self._timeout = timeout_seconds

    async def post_pr_impact(
        self,
        *,
        repo: str,
        pr_number: int,
        head_sha: str,
        comment_body: str,
        has_drift: bool,
    ) -> None:
        if not self._token:
            return

        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
        }
        comment_url = f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments"
        check_url = f"https://api.github.com/repos/{repo}/check-runs"
        conclusion = "action_required" if has_drift else "success"

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            res_comment = await client.post(
                comment_url, headers=headers, json={"body": comment_body}
            )
            res_comment.raise_for_status()

            res_check = await client.post(
                check_url,
                headers=headers,
                json={
                    "name": "Annexa AI Act Compliance",
                    "head_sha": head_sha,
                    "status": "completed",
                    "conclusion": conclusion,
                    "output": {
                        "title": "AI-BOM Drift Check",
                        "summary": comment_body,
                    },
                },
            )
            res_check.raise_for_status()


class InMemoryDriftStores(DriftBaselineStore, AISystemStore, DriftAlertPublisher):
    def __init__(self) -> None:
        self.baselines: dict[tuple[TenantId, str], BomSnapshot] = {}
        self.systems: dict[tuple[TenantId, SystemId], AISystem] = {}
        self.alerts: list[dict[str, object]] = []

    async def get_baseline(self, tenant_id: TenantId, repo: str) -> BomSnapshot | None:
        return self.baselines.get((tenant_id, repo))

    async def get_by_id(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> AISystem | None:
        return self.systems.get((tenant_id, system_id))

    async def save(self, system: AISystem) -> None:
        self.systems[(system.tenant_id, system.id)] = system

    async def publish_drift_alert(
        self,
        *,
        tenant_id: TenantId,
        system_id: SystemId,
        repo: str,
        pr_number: int,
        diff: BomDiff,
    ) -> None:
        self.alerts.append(
            {
                "tenant_id": str(tenant_id),
                "system_id": str(system_id),
                "repo": repo,
                "pr_number": pr_number,
                "added": [c.name for c in diff.added],
            }
        )
