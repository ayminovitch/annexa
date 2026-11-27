import uuid
from typing import NewType

TenantId = NewType("TenantId", uuid.UUID)
UserId = NewType("UserId", uuid.UUID)
SystemId = NewType("SystemId", uuid.UUID)
ChunkId = NewType("ChunkId", uuid.UUID)
EvidenceId = NewType("EvidenceId", uuid.UUID)
OutboxId = NewType("OutboxId", uuid.UUID)
ApiKeyId = NewType("ApiKeyId", uuid.UUID)
AssessmentId = NewType("AssessmentId", uuid.UUID)
NotificationTargetId = NewType("NotificationTargetId", uuid.UUID)
IncidentId = NewType("IncidentId", uuid.UUID)


def generate_uuid() -> uuid.UUID:
    return uuid.uuid4()
