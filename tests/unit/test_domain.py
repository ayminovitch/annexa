import uuid
from datetime import UTC, datetime, timedelta

import pytest

from annexa.assessment.domain.entities import Assessment, Screening
from annexa.identity.domain.entities import Permission, Principal, PrincipalKind, Role
from annexa.identity.domain.policies import can_assign_role, permissions_for, require
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.exceptions import InvalidStateTransitionError
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.notifications.domain.outbox import (
    NotificationChannel,
    NotificationTarget,
    OutboxMessage,
    OutboxStatus,
)
from annexa.shared.domain.exceptions import ConflictError, InvalidInputError, PermissionDeniedError
from annexa.shared.domain.ids import (
    AssessmentId,
    NotificationTargetId,
    OutboxId,
    SystemId,
    TenantId,
    UserId,
)

NOW = datetime(2026, 11, 27, tzinfo=UTC)


def make_system(**overrides: object) -> AISystem:
    fields: dict[str, object] = {
        "id": SystemId(uuid.uuid4()),
        "tenant_id": TenantId(uuid.uuid4()),
        "name": "  Candidate Screener ",
        "description": "Ranks applicants",
        "owner_id": UserId(uuid.uuid4()),
        "created_at": NOW,
    }
    fields.update(overrides)
    return AISystem(**fields)  # type: ignore[arg-type]


def test_new_system_is_draft_and_name_is_trimmed() -> None:
    system = make_system()
    assert system.state == SystemState.DRAFT
    assert system.name == "Candidate Screener"
    assert system.risk_tier == RiskTier.UNCLASSIFIED


def test_state_cannot_be_injected_through_constructor() -> None:
    with pytest.raises(TypeError):
        AISystem(  # type: ignore[call-arg]
            id=SystemId(uuid.uuid4()),
            tenant_id=TenantId(uuid.uuid4()),
            name="x",
            description="",
            owner_id=UserId(uuid.uuid4()),
            created_at=NOW,
            _state=SystemState.APPROVED,
        )


def test_full_lifecycle() -> None:
    system = make_system()
    system.submit_for_review(NOW)
    system.approve(RiskTier.HIGH_RISK, ProviderRole.PROVIDER, NOW)
    system.mark_stale(NOW + timedelta(days=1))
    assert system.state == SystemState.STALE
    system.submit_for_review(NOW + timedelta(days=2))
    system.return_to_draft(NOW + timedelta(days=3))
    system.retire(NOW + timedelta(days=4))
    assert system.state == SystemState.RETIRED
    assert system.updated_at == NOW + timedelta(days=4)


@pytest.mark.parametrize(
    "action",
    [
        lambda s: s.approve(RiskTier.HIGH_RISK, ProviderRole.PROVIDER, NOW),
        lambda s: s.mark_stale(NOW),
        lambda s: s.return_to_draft(NOW),
    ],
)
def test_invalid_transitions_from_draft(action: object) -> None:
    with pytest.raises(InvalidStateTransitionError):
        action(make_system())  # type: ignore[operator]


def test_cannot_approve_unclassified() -> None:
    system = make_system()
    system.submit_for_review(NOW)
    with pytest.raises(InvalidInputError):
        system.approve(RiskTier.UNCLASSIFIED, ProviderRole.PROVIDER, NOW)


def test_name_validation() -> None:
    with pytest.raises(InvalidInputError):
        make_system(name="   ")
    with pytest.raises(InvalidInputError):
        make_system(name="x" * 201)


def _assessment() -> Assessment:
    return Assessment(
        id=AssessmentId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        system_id=SystemId(uuid.uuid4()),
        screening=Screening(
            risk_tier=RiskTier.TRANSPARENCY_RISK,
            provider_role=ProviderRole.DEPLOYER,
            justification="chatbot",
        ),
        rulepack_version="1",
        requested_by=None,
        created_at=NOW,
    )


def test_assessment_override_is_recorded_and_decision_is_final() -> None:
    assessment = _assessment()
    assessment.approve(
        tier=RiskTier.HIGH_RISK,
        role=ProviderRole.DEPLOYER,
        note="Used for hiring",
        reviewer=UserId(uuid.uuid4()),
        now=NOW,
    )
    assert assessment.overridden is True
    with pytest.raises(ConflictError):
        assessment.reject(note="late", reviewer=UserId(uuid.uuid4()), now=NOW)


def test_role_permissions() -> None:
    assert Permission.SYSTEMS_APPROVE in permissions_for(Role.COMPLIANCE_OFFICER)
    assert Permission.SYSTEMS_APPROVE not in permissions_for(Role.ENGINEER)
    assert Permission.EVIDENCE_WRITE not in permissions_for(Role.AUDITOR)
    assert Permission.SYSTEMS_APPROVE not in permissions_for(Role.ADMIN)
    assert can_assign_role(Role.ADMIN, Role.ENGINEER)
    assert not can_assign_role(Role.ADMIN, Role.OWNER)
    assert not can_assign_role(Role.ENGINEER, Role.AUDITOR)


def test_require_raises_for_missing_permission() -> None:
    auditor = Principal(
        kind=PrincipalKind.USER,
        subject_id="u",
        tenant_id=TenantId(uuid.uuid4()),
        permissions=permissions_for(Role.AUDITOR),
        role=Role.AUDITOR,
    )
    with pytest.raises(PermissionDeniedError):
        require(auditor, Permission.EVIDENCE_WRITE)


def _message() -> OutboxMessage:
    return OutboxMessage(
        id=OutboxId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        event_type="system.stale",
        channel=NotificationChannel.SLACK,
        recipient="https://hooks.example.com/x",
        payload={},
        next_attempt_at=NOW,
        created_at=NOW,
        max_attempts=3,
    )


def test_outbox_backoff_grows_with_jitter_and_dead_letters() -> None:
    msg = _message()
    msg.record_failure("boom", NOW)
    first_delay = (msg.next_attempt_at - NOW).total_seconds()
    assert msg.status == OutboxStatus.PENDING
    assert 10 <= first_delay <= 20
    msg.record_failure("boom", NOW)
    assert 20 <= (msg.next_attempt_at - NOW).total_seconds() <= 40
    msg.record_failure("boom", NOW)
    assert msg.status == OutboxStatus.FAILED


def test_permanent_failure_dead_letters_immediately() -> None:
    msg = _message()
    msg.record_failure("rejected", NOW, permanent=True)
    assert msg.status == OutboxStatus.FAILED
    assert msg.attempts == 1


def test_notification_target_filters_events() -> None:
    target = NotificationTarget(
        id=NotificationTargetId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        channel=NotificationChannel.EMAIL,
        destination="a@b.co",
        event_types=frozenset({"system.stale"}),
        created_at=NOW,
    )
    assert target.wants("system.stale")
    assert not target.wants("system.approved")
