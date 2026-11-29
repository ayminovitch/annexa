from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from annexa.assessment.infrastructure.orm import SqlAlchemyAssessmentRepository
from annexa.compliance.infrastructure.home_orm import SqlAlchemyTaskRepository
from annexa.compliance.infrastructure.literacy_orm import (
    SqlAlchemyCompletionRepository,
    SqlAlchemyLearnerRepository,
    SqlAlchemyModuleRepository,
)
from annexa.compliance.infrastructure.monitoring_orm import (
    SqlAlchemyMonitoringSettingsRepository,
)
from annexa.compliance.infrastructure.orm import (
    SqlAlchemyIncidentRepository,
    SqlAlchemyTransparencyRepository,
)
from annexa.compliance.infrastructure.suppliers_orm import (
    SqlAlchemyQuestionnaireRepository,
    SqlAlchemySupplierRepository,
)
from annexa.compliance.infrastructure.trust_orm import SqlAlchemyTrustRepository
from annexa.drift.infrastructure.github import (
    SqlAlchemyBaselineStore,
    SqlAlchemyDeliveryLog,
)
from annexa.evidence.infrastructure.orm import SqlAlchemyEvidenceRepository
from annexa.identity.infrastructure.orm import (
    SqlAlchemyApiKeyRepository,
    SqlAlchemyAuthTokenRepository,
    SqlAlchemyOidcConfigRepository,
    SqlAlchemyTenantRepository,
    SqlAlchemyUserRepository,
)
from annexa.inventory.infrastructure.orm import SqlAlchemySystemRepository
from annexa.notifications.application.outbox import OutboxEventPublisher
from annexa.notifications.infrastructure.orm import (
    SqlAlchemyNotificationTargetRepository,
    SqlAlchemyOutboxRepository,
)
from annexa.regulation.infrastructure.orm import SqlAlchemyChunkRepository
from annexa.regulation.infrastructure.watch import SqlAlchemyWatchRepository
from annexa.shared.domain.ids import TenantId
from annexa.shared.domain.time import Clock
from annexa.shared.infrastructure.audit import SqlAlchemyAuditLog
from annexa.shared.infrastructure.uow import SqlAlchemyUnitOfWork


class AppUnitOfWork(SqlAlchemyUnitOfWork):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        *,
        tenant_id: TenantId | None = None,
        bypass_tenant_isolation: bool = False,
    ) -> None:
        super().__init__(
            session_factory,
            tenant_id=tenant_id,
            bypass_tenant_isolation=bypass_tenant_isolation,
        )
        self._clock = clock

    def _on_enter(self) -> None:
        s, t = self.session, self.tenant_id
        self.tenants = SqlAlchemyTenantRepository(s)
        self.users = SqlAlchemyUserRepository(s, t)
        self.api_keys = SqlAlchemyApiKeyRepository(s, t)
        self.systems = SqlAlchemySystemRepository(s, t)
        self.assessments = SqlAlchemyAssessmentRepository(s, t)
        self.evidence = SqlAlchemyEvidenceRepository(s, t)
        self.outbox = SqlAlchemyOutboxRepository(s)
        self.notification_targets = SqlAlchemyNotificationTargetRepository(s, t)
        self.events = OutboxEventPublisher(self.notification_targets, self.outbox, self._clock)
        self.baselines = SqlAlchemyBaselineStore(s, t, self._clock)
        self.deliveries = SqlAlchemyDeliveryLog(s, self._clock)
        self.chunks = SqlAlchemyChunkRepository(s)
        self.regulation_watch = SqlAlchemyWatchRepository(s)
        self.audit = SqlAlchemyAuditLog(s, t, self._clock)
        self.auth_tokens = SqlAlchemyAuthTokenRepository(s, t)
        self.oidc_configs = SqlAlchemyOidcConfigRepository(s)
        self.incidents = SqlAlchemyIncidentRepository(s, t)
        self.transparency = SqlAlchemyTransparencyRepository(s, t)
        self.suppliers = SqlAlchemySupplierRepository(s, t)
        self.questionnaires = SqlAlchemyQuestionnaireRepository(s, t)
        self.trust = SqlAlchemyTrustRepository(s, t)
        self.literacy_modules = SqlAlchemyModuleRepository(s, t)
        self.learners = SqlAlchemyLearnerRepository(s, t)
        self.completions = SqlAlchemyCompletionRepository(s, t)
        self.monitoring = SqlAlchemyMonitoringSettingsRepository(s, t)
        self.tasks = SqlAlchemyTaskRepository(s, t)

    async def __aenter__(self) -> Self:
        await super().__aenter__()
        return self
