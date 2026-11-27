from dataclasses import dataclass
from typing import Protocol

from annexa.drift.domain.bom import BomDiff, BomSnapshot, diff_boms
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.domain.ids import SystemId, TenantId
from annexa.shared.domain.time import Clock


class DriftBaselineStore(Protocol):
    async def get_baseline(
        self, tenant_id: TenantId, repo: str
    ) -> BomSnapshot | None: ...


class AISystemStore(Protocol):
    async def get_by_id(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> AISystem | None: ...

    async def save(self, system: AISystem) -> None: ...


class GitHubReporter(Protocol):
    async def post_pr_impact(
        self,
        *,
        repo: str,
        pr_number: int,
        head_sha: str,
        comment_body: str,
        has_drift: bool,
    ) -> None: ...


class DriftAlertPublisher(Protocol):
    async def publish_drift_alert(
        self,
        *,
        tenant_id: TenantId,
        system_id: SystemId,
        repo: str,
        pr_number: int,
        diff: BomDiff,
    ) -> None: ...


@dataclass(frozen=True, kw_only=True)
class AnalyzePrDriftCommand:
    tenant_id: TenantId
    system_id: SystemId
    repo: str
    pr_number: int
    head_sha: str
    candidate_bom: BomSnapshot


@dataclass(frozen=True, kw_only=True)
class DriftAnalysisResult:
    has_drift: bool
    marked_stale: bool
    added_count: int
    removed_count: int
    changed_count: int
    comment_body: str


class DriftImpactService:
    def __init__(
        self,
        *,
        baselines: DriftBaselineStore,
        systems: AISystemStore,
        reporter: GitHubReporter,
        alerts: DriftAlertPublisher,
        clock: Clock,
    ) -> None:
        self._baselines = baselines
        self._systems = systems
        self._reporter = reporter
        self._alerts = alerts
        self._clock = clock

    async def analyze_pr(self, cmd: AnalyzePrDriftCommand) -> DriftAnalysisResult:
        baseline = await self._baselines.get_baseline(cmd.tenant_id, cmd.repo)
        if baseline is None:
            baseline = BomSnapshot(components=())

        diff = diff_boms(baseline, cmd.candidate_bom)
        comment_body = diff.format_pr_comment()
        marked_stale = False

        if diff.has_drift:
            system = await self._systems.get_by_id(cmd.tenant_id, cmd.system_id)
            if system is not None and system.state == SystemState.APPROVED:
                system.mark_stale(self._clock.now())
                await self._systems.save(system)
                marked_stale = True

            await self._alerts.publish_drift_alert(
                tenant_id=cmd.tenant_id,
                system_id=cmd.system_id,
                repo=cmd.repo,
                pr_number=cmd.pr_number,
                diff=diff,
            )

        await self._reporter.post_pr_impact(
            repo=cmd.repo,
            pr_number=cmd.pr_number,
            head_sha=cmd.head_sha,
            comment_body=comment_body,
            has_drift=diff.has_drift,
        )

        return DriftAnalysisResult(
            has_drift=diff.has_drift,
            marked_stale=marked_stale,
            added_count=len(diff.added),
            removed_count=len(diff.removed),
            changed_count=len(diff.changed),
            comment_body=comment_body,
        )
