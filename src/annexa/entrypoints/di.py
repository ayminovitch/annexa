from collections.abc import Callable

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


_container = Container()


def get_container() -> Container:
    return _container
