from typing import Protocol

from annexa.assessment.domain.entities import Assessment, Screening
from annexa.shared.domain.ids import AssessmentId, SystemId


class UseCaseClassifier(Protocol):
    async def classify(self, description: str) -> Screening: ...


class AssessmentRepository(Protocol):
    async def add(self, assessment: Assessment) -> None: ...

    async def get(self, assessment_id: AssessmentId) -> Assessment | None: ...

    async def save(self, assessment: Assessment) -> None: ...

    async def list_for_system(self, system_id: SystemId) -> list[Assessment]: ...

    async def pending_for_system(self, system_id: SystemId) -> Assessment | None: ...
