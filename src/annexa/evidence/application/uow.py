from typing import Protocol

from annexa.evidence.application.service import EvidenceRepository
from annexa.shared.application.uow import UnitOfWork


class EvidenceUnitOfWork(UnitOfWork, Protocol):

    @property
    def evidence(self) -> EvidenceRepository: ...