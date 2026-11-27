import re
import uuid
from datetime import datetime
from typing import Any

import httpx
import structlog
from sqlalchemy import ForeignKey, String, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.drift.application.service import (
    BaselineStore,
    DeliveryLog,
    PullRequestReporter,
)
from annexa.drift.domain.bom import BomSnapshot
from annexa.shared.domain.ids import TenantId
from annexa.shared.domain.time import Clock
from annexa.shared.infrastructure.database import Base, TenantScoped

logger = structlog.get_logger()

REPOSITORY_PATTERN = re.compile(r"^(?!\.)[A-Za-z0-9_.-]{1,100}/(?!\.)[A-Za-z0-9_.-]{1,100}$")


class DriftBaselineModel(Base):
    __tablename__ = "drift_baselines"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    repository: Mapped[str] = mapped_column(String(200), primary_key=True)
    bom: Mapped[dict[str, Any]] = mapped_column(JSONB)
    commit_sha: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column()


class WebhookDeliveryModel(Base):
    __tablename__ = "webhook_deliveries"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    delivery_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    received_at: Mapped[datetime] = mapped_column()


class SqlAlchemyBaselineStore(TenantScoped, BaselineStore):
    def __init__(self, session: AsyncSession, tenant_id: TenantId | None, clock: Clock) -> None:
        super().__init__(session, tenant_id)
        self._clock = clock

    async def get(self, repository: str) -> BomSnapshot | None:
        result = await self._session.execute(
            self._scope(
                select(DriftBaselineModel.bom).where(
                    DriftBaselineModel.repository == repository.lower()
                ),
                DriftBaselineModel.tenant_id,
            )
        )
        bom = result.scalar_one_or_none()
        return BomSnapshot.from_cyclonedx(bom) if bom is not None else None

    async def put(
        self, tenant_id: TenantId, repository: str, bom: BomSnapshot, commit_sha: str
    ) -> None:
        values = {
            "tenant_id": tenant_id,
            "repository": repository.lower(),
            "bom": bom.to_cyclonedx(),
            "commit_sha": commit_sha,
            "updated_at": self._clock.now(),
        }
        stmt = insert(DriftBaselineModel).values(**values)
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=["tenant_id", "repository"],
                set_={k: stmt.excluded[k] for k in ("bom", "commit_sha", "updated_at")},
            )
        )


class SqlAlchemyDeliveryLog(DeliveryLog):
    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._session = session
        self._clock = clock

    async def record(self, tenant_id: TenantId, delivery_id: str) -> bool:
        result = await self._session.execute(
            insert(WebhookDeliveryModel)
            .values(
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                received_at=self._clock.now(),
            )
            .on_conflict_do_nothing()
            .returning(WebhookDeliveryModel.delivery_id)
        )
        return result.first() is not None


class GitHubPullRequestReporter(PullRequestReporter):
    def __init__(
        self,
        token: str | None,
        api_url: str = "https://api.github.com",
        timeout_seconds: float = 10.0,
    ) -> None:
        self._token = token
        self._api_url = api_url.rstrip("/")
        self._timeout = timeout_seconds

    async def report(
        self,
        *,
        repository: str,
        pr_number: int,
        head_sha: str,
        comment: str,
        has_drift: bool,
    ) -> None:
        if not self._token:
            logger.info("pull_request_report_skipped", reason="GITHUB_TOKEN not set")
            return
        if not REPOSITORY_PATTERN.match(repository) or not re.fullmatch(
            r"[0-9a-f]{7,64}", head_sha
        ):
            raise ValueError("Invalid repository or commit SHA")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(
            base_url=self._api_url, timeout=self._timeout, headers=headers
        ) as client:
            response = await client.post(
                f"/repos/{repository}/issues/{pr_number}/comments",
                json={"body": comment},
            )
            response.raise_for_status()
            check = await client.post(
                f"/repos/{repository}/check-runs",
                json={
                    "name": "Annexa AI Act compliance",
                    "head_sha": head_sha,
                    "status": "completed",
                    "conclusion": "action_required" if has_drift else "success",
                    "output": {"title": "AI-BOM drift check", "summary": comment},
                },
            )
            if check.status_code == 403:
                logger.info(
                    "check_run_skipped",
                    reason="token cannot create check runs; use a GitHub App token",
                )
            else:
                check.raise_for_status()
