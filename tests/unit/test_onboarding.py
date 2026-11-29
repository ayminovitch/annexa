import uuid
from datetime import UTC, datetime

from annexa.entrypoints.onboarding import build_onboarding
from annexa.identity.domain.entities import Principal, PrincipalKind, Role
from annexa.identity.domain.policies import permissions_for
from annexa.inventory.domain.entities import AISystem
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier, SystemState
from annexa.shared.domain.ids import SystemId, TenantId, UserId

TENANT = TenantId(uuid.uuid4())


def principal(role: Role) -> Principal:
    return Principal(
        kind=PrincipalKind.USER,
        subject_id="u",
        tenant_id=TENANT,
        permissions=permissions_for(role),
        role=role,
    )


def system(state: SystemState = SystemState.DRAFT) -> AISystem:
    now = datetime(2026, 11, 29, tzinfo=UTC)
    return AISystem.restore(
        id=SystemId(uuid.uuid4()),
        tenant_id=TENANT,
        name="Support assistant",
        description="Chat assistant",
        owner_id=UserId(uuid.uuid4()),
        repository=None,
        provider_role=ProviderRole.PROVIDER,
        risk_tier=RiskTier.TRANSPARENCY_RISK,
        version=1,
        state=state,
        created_at=now,
        updated_at=now,
    )


def test_a_new_organisation_starts_at_the_first_step() -> None:
    flow = build_onboarding(
        principal(Role.OWNER), [], answered=set(), has_evidence=False, member_count=1
    )
    assert flow.completed == 0
    assert len(flow.steps) == 6
    assert flow.current is flow.steps[0]
    assert flow.steps[0].href == "#add-title"


def test_progress_follows_the_register() -> None:
    draft = system()
    flow = build_onboarding(
        principal(Role.OWNER), [draft], answered=set(), has_evidence=False, member_count=1
    )
    assert flow.completed == 1
    assert flow.current is not None and flow.current.href == f"/console/systems/{draft.id}"

    approved = system(SystemState.APPROVED)
    flow = build_onboarding(
        principal(Role.OWNER), [approved], answered=set(), has_evidence=False, member_count=1
    )
    assert flow.completed == 3
    assert flow.current is not None
    assert flow.current.href == f"/console/systems/{approved.id}/transparency"

    flow = build_onboarding(
        principal(Role.OWNER),
        [approved],
        answered={approved.id},
        has_evidence=True,
        member_count=2,
    )
    assert flow.finished


def test_retired_systems_do_not_count() -> None:
    flow = build_onboarding(
        principal(Role.OWNER),
        [system(SystemState.RETIRED)],
        answered=set(),
        has_evidence=False,
        member_count=1,
    )
    assert flow.completed == 0


def test_steps_explain_who_can_do_them() -> None:
    engineer = build_onboarding(
        principal(Role.ENGINEER),
        [system(SystemState.IN_REVIEW)],
        answered=set(),
        has_evidence=False,
        member_count=None,
    )
    assert len(engineer.steps) == 5
    assert engineer.steps[2].blocked is not None
    auditor = build_onboarding(
        principal(Role.AUDITOR), [], answered=set(), has_evidence=False, member_count=None
    )
    assert auditor.steps[0].blocked is not None
