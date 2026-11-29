from datetime import UTC, date, datetime, timedelta

from annexa.compliance.application.home import next_monday, person_for
from annexa.compliance.domain.home import (
    Activity,
    Check,
    Task,
    Tone,
    describe_due,
    momentum,
    rank,
    readiness,
    stages,
)

TODAY = date(2026, 11, 29)


def task(key: str, due: date | None = None, check: str | None = None) -> Task:
    return Task(key=key, title=key, why="", action="Go", href="/", due=due, check=check)


def test_due_labels() -> None:
    assert describe_due(None, TODAY) == (Tone.LATER, "When you can")
    assert describe_due(TODAY, TODAY) == (Tone.DUE, "Due today")
    assert describe_due(TODAY + timedelta(days=1), TODAY) == (Tone.DUE, "Due tomorrow")
    assert describe_due(date(2026, 12, 2), TODAY) == (Tone.DUE, "Due Wednesday")
    assert describe_due(date(2026, 12, 11), TODAY) == (Tone.LATER, "Due 11 Dec")
    assert describe_due(date(2026, 11, 27), TODAY) == (Tone.LATE, "Late, 2 days")
    assert describe_due(date(2026, 11, 28), TODAY) == (Tone.LATE, "Late, 1 day")
    since = date(2026, 8, 2)
    assert describe_due(since, TODAY, since) == (Tone.LATE, "Late since August")
    assert describe_due(since, date(2027, 1, 5), since) == (Tone.LATE, "Late since Aug 2026")


def test_readiness_and_gains() -> None:
    ready = readiness(
        [Check(key="a", met=True), Check(key="b", met=False), Check(key="c", met=False)]
    )
    assert (ready.met, ready.total, ready.percent, ready.per_check) == (1, 3, 33, 33)
    assert readiness([]).percent == 0
    ranked = rank(
        [
            task("later", check="b"),
            task("late", due=TODAY - timedelta(days=3)),
            task("soon", due=TODAY + timedelta(days=2), check="c"),
            task("done-check", due=TODAY + timedelta(days=2), check="a"),
        ],
        TODAY,
        ready,
        {"b", "c"},
    )
    assert [r.task.key for r in ranked] == ["late", "soon", "done-check", "later"]
    assert [r.gain for r in ranked] == [0, 33, 0, 33]


def test_stages() -> None:
    ready = readiness([Check(key=str(n), met=n < 9) for n in range(10)])
    result = stages(systems=4, classified=4, ready=ready)
    assert [s.done for s in result] == [True, True, True, True]
    assert result[3].value == "Ready"
    empty = stages(systems=0, classified=0, ready=readiness([]))
    assert empty[0].value == "None yet" and not any(s.done for s in empty)
    assert empty[3].value == "Unlocks at 90%"
    partly = stages(systems=4, classified=3, ready=ready)
    assert partly[2].done and not partly[3].done


def test_momentum_counts_work_only() -> None:
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    activity = [
        Activity(actor="me", at=now - timedelta(hours=1), action="assessment.approved"),
        Activity(actor="me", at=now - timedelta(hours=2), action="incident.reported"),
        Activity(actor="you", at=now - timedelta(days=2), action="system.created"),
        Activity(actor="me", at=now - timedelta(hours=3), action="auth.login"),
        Activity(actor="me", at=now - timedelta(hours=3), action="task.assigned"),
        Activity(actor="you", at=now - timedelta(weeks=3), action="literacy.links_issued"),
        Activity(actor="you", at=now - timedelta(weeks=20), action="system.created"),
    ]
    result = momentum(activity, now)
    assert len(result.weeks) == 8 and result.weeks[-1].label == "Now"
    assert result.this_week == 3
    assert result.today_by_actor == {"me": 2}
    assert result.week_by_actor == {"me": 2, "you": 1}
    assert sum(w.count for w in result.weeks) == 4
    assert result.best_previous == 1


def test_people_and_mondays() -> None:
    person = person_for("1", "lena.vogt@acme.test")
    assert (person.name, person.initials) == ("Lena Vogt", "LV")
    assert next_monday(datetime(2026, 11, 29, 18, tzinfo=UTC)) == datetime(
        2026, 11, 30, 7, tzinfo=UTC
    )
    assert next_monday(datetime(2026, 11, 30, 9, tzinfo=UTC)).date() == date(2026, 12, 7)
