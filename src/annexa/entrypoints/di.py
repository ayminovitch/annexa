from collections.abc import Callable

from annexa.drift.application.service import (
    AISystemStore,
    DriftAlertPublisher,
    DriftBaselineStore,
    GitHubReporter,
)
from annexa.drift.infrastructure.github import (
    GitHubApiReporter,
    InMemoryDriftStores,
)
from annexa.evidence.application.uow import EvidenceUnitOfWork
from annexa.evidence.infrastructure.orm import SqlAlchemyEvidenceUnitOfWork
from annexa.regulation.application.ports import LLMProvider
from annexa.regulation.infrastructure.llm_google import GoogleGenAIProvider
from annexa.shared.domain.time import Clock, SystemClock


class Container:
    def __init__(self) -> None:
        self.clock: Clock = SystemClock()
        self.llm_provider: LLMProvider = GoogleGenAIProvider()
        self.evidence_uow_factory: Callable[[], EvidenceUnitOfWork] = (
            SqlAlchemyEvidenceUnitOfWork
        )
        drift_stores = InMemoryDriftStores()
        self.drift_baselines: DriftBaselineStore = drift_stores
        self.drift_systems: AISystemStore = drift_stores
        self.drift_alerts: DriftAlertPublisher = drift_stores
        self.github_reporter: GitHubReporter = GitHubApiReporter()


_container = Container()


def get_container() -> Container:
    return _container
