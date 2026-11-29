import json
from datetime import UTC, datetime, timedelta

from annexa.compliance.domain.monitoring import AlertKind, Observation, build_report
from annexa.evidence.domain.otlp import parse_traces
from annexa.evidence.domain.redaction import redact, redact_text

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)


def obs(
    days_ago: float,
    outcome: str = "ok",
    override: bool = False,
    latency: int = 100,
    group: str | None = None,
) -> Observation:
    return Observation(
        at=NOW - timedelta(days=days_ago),
        outcome=outcome,
        override=override,
        latency_ms=latency,
        group=group,
    )


def kinds(report: object) -> set[AlertKind]:
    return {a.kind for a in report.alerts}  # type: ignore[attr-defined]


def test_quiet_system_has_no_alerts() -> None:
    data = [obs(d / 4) for d in range(1, 140)]
    report = build_report(data, NOW)
    assert report.alerts == [] and len(report.weeks) == 12
    assert sum(w.count for w in report.weeks) == report.total


def test_detects_rising_overrides_and_outcome_shift() -> None:
    baseline = [obs(10 + d / 2, "shortlisted") for d in range(40)]
    recent = [obs(d / 10, "rejected", override=d % 3 == 0) for d in range(30)]
    report = build_report(baseline + recent, NOW)
    assert {AlertKind.OVERRIDES, AlertKind.OUTCOMES} <= kinds(report)
    assert report.override_rate_baseline == 0


def test_detects_silence_and_slowdown() -> None:
    silent = build_report([obs(10 + d / 2) for d in range(30)], NOW)
    assert kinds(silent) == {AlertKind.SILENT}
    slow = build_report(
        [obs(10 + d / 2, latency=200) for d in range(30)]
        + [obs(d / 10, latency=900) for d in range(30)],
        NOW,
    )
    assert AlertKind.LATENCY in kinds(slow)


def test_four_fifths_rule() -> None:
    data = [obs(d / 10, "approved" if d % 2 else "declined", group="A") for d in range(40)]
    data += [obs(d / 10, "approved" if d % 5 == 0 else "declined", group="B") for d in range(40)]
    plain = build_report(data, NOW)
    assert plain.groups == [] and AlertKind.DISPARITY not in kinds(plain)
    fair = build_report(data, NOW, favourable=frozenset({"approved"}))
    assert {g.group for g in fair.groups} == {"A", "B"}
    assert fair.disparity_ratio is not None and fair.disparity_ratio < 0.8
    assert AlertKind.DISPARITY in kinds(fair)


def test_redaction() -> None:
    text = "Mail sam@acme.example, IBAN DE89 3704 0044 0532 0130 00, card 4111 1111 1111 1111"
    cleaned = redact_text(text)
    assert "sam@" not in cleaned and "DE89" not in cleaned and "4111" not in cleaned
    assert redact({"a": ["call +49 30 1234567"]}) == {"a": ["call [phone]"]}


def span(**attrs: object) -> dict[str, object]:
    values = []
    for key, value in attrs.items():
        if isinstance(value, bool):
            v: dict[str, object] = {"boolValue": value}
        elif isinstance(value, int):
            v = {"intValue": str(value)}
        elif isinstance(value, list):
            v = {"arrayValue": {"values": [{"stringValue": x} for x in value]}}
        else:
            v = {"stringValue": value}
        values.append({"key": key.replace("__", "."), "value": v})
    return {
        "traceId": "a" * 32,
        "spanId": "b" * 16,
        "name": "chat",
        "startTimeUnixNano": "1700000000000000000",
        "endTimeUnixNano": "1700000000250000000",
        "attributes": values,
    }


def test_otlp_maps_gen_ai_spans() -> None:
    body = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": "Fin"}}]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            span(
                                **{
                                    "gen_ai.request.model": "gpt-4.1",
                                    "gen_ai.usage.input_tokens": 100,
                                    "gen_ai.usage.output_tokens": 20,
                                    "gen_ai.response.finish_reasons": ["stop"],
                                    "annexa.group": "B",
                                    "annexa.attr.case": "mail sam@acme.example",
                                }
                            ),
                            {"traceId": "c" * 32, "spanId": "d" * 16, "name": "http"},
                        ]
                    }
                ],
            }
        ]
    }
    parsed = parse_traces(json.loads(json.dumps(body)))
    assert parsed.skipped == 1 and len(parsed.spans) == 1
    s = parsed.spans[0]
    assert s.service_name == "Fin" and s.system_id is None
    assert s.model == "gpt-4.1" and s.tokens_used == 120 and s.latency_ms == 250
    assert s.decision_outcome == "stop" and s.idempotency_key == f"otlp:{'a' * 32}:{'b' * 16}"
    assert s.payload["group"] == "B" and s.payload["attributes"] == {"case": "mail [email]"}


def test_otlp_outcome_and_override_attributes() -> None:
    s = parse_traces(
        {
            "resourceSpans": [
                {
                    "scopeSpans": [
                        {
                            "spans": [
                                span(
                                    **{
                                        "annexa.system_id": "x",
                                        "annexa.decision_outcome": "approved",
                                        "annexa.human_override": True,
                                    }
                                )
                            ]
                        }
                    ]
                }
            ]
        }
    ).spans[0]
    assert s.system_id == "x" and s.decision_outcome == "approved" and s.human_override
