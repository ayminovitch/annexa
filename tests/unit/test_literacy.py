import uuid
from datetime import UTC, datetime, timedelta

import pytest

from annexa.compliance.domain.literacy import (
    STARTER_MODULES,
    Completion,
    CompletionMethod,
    Learner,
    LearnerStatus,
    TrainingModule,
    parse_learners,
    progress,
    status_for,
)
from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import TenantId

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)
TENANT = TenantId(uuid.uuid4())


def module(**changes: object) -> TrainingModule:
    values: dict[str, object] = {
        "id": str(uuid.uuid4()),
        "tenant_id": TENANT,
        "title": "Basics",
        "body": "Content",
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(changes)
    return TrainingModule(**values)  # type: ignore[arg-type]


def learner(group: str = "") -> Learner:
    return Learner(
        id=str(uuid.uuid4()),
        tenant_id=TENANT,
        name=" Sam  Lee ",
        email="Sam@X.example",
        group=group,
        created_at=NOW,
    )


def done(
    person: Learner, m: TrainingModule, at: datetime, revision: int | None = None
) -> Completion:
    return Completion(
        id=str(uuid.uuid4()),
        tenant_id=TENANT,
        learner_id=person.id,
        module_id=m.id,
        revision=m.revision if revision is None else revision,
        completed_at=at,
        method=CompletionMethod.SELF_ATTESTED,
    )


def test_module_validation() -> None:
    with pytest.raises(InvalidInputError):
        module(title=" ")
    with pytest.raises(InvalidInputError):
        module(body="", url=None)
    with pytest.raises(InvalidInputError):
        module(url="example.com")
    with pytest.raises(InvalidInputError):
        module(renewal_months=0)
    assert module(body="", url="https://lms.example/course").url


def test_groups_decide_who_needs_a_module() -> None:
    everyone = module()
    hr = module(groups=("HR",))
    assert everyone.applies_to("") and everyone.applies_to("Sales")
    assert hr.applies_to("hr") and not hr.applies_to("Sales")
    assert not module(active=False).applies_to("")


def test_status_follows_completions_revisions_and_renewal() -> None:
    m = module(renewal_months=12)
    person = learner()
    assert status_for(m, [], NOW).status == LearnerStatus.DUE
    recent = status_for(m, [done(person, m, NOW - timedelta(days=30))], NOW)
    assert recent.status == LearnerStatus.DONE and recent.expires_at is not None
    old = status_for(m, [done(person, m, NOW - timedelta(days=400))], NOW)
    assert old.status == LearnerStatus.EXPIRED
    revised = m.revise(by=None, at=NOW, retrain=True)
    assert revised.revision == 2
    assert status_for(revised, [done(person, m, NOW)], NOW).status == LearnerStatus.DUE
    never = module(renewal_months=None)
    assert status_for(never, [done(person, never, NOW - timedelta(days=4000))], NOW).status == (
        LearnerStatus.DONE
    )


def test_progress_lists_only_assigned_modules() -> None:
    person = learner("Engineering")
    general, hr = module(), module(groups=("HR",))
    result = progress(person, [general, hr], [done(person, general, NOW)], NOW)
    assert [i.module.id for i in result.items] == [general.id]
    assert result.complete
    assert person.name == "Sam Lee" and person.email == "sam@x.example"


def test_parse_learners() -> None:
    rows = parse_learners("name,email,group\nSam Lee, sam@x.example, HR\nAna;ana@x.example\n\n")
    assert rows == [("Sam Lee", "sam@x.example", "HR"), ("Ana", "ana@x.example", "")]
    with pytest.raises(InvalidInputError, match="Line 1"):
        parse_learners("Sam Lee, not-an-email")
    with pytest.raises(InvalidInputError):
        parse_learners("only-a-name")
    with pytest.raises(InvalidInputError):
        parse_learners("Sam, sam@x.example, <script>")


def test_starter_modules_are_valid() -> None:
    for spec in STARTER_MODULES:
        built = module(
            title=spec["title"], summary=spec["summary"], body=spec["body"], groups=spec["groups"]
        )
        assert len(built.body) > 500
