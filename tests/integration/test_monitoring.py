from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from annexa.entrypoints.di import Container
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in
from tests.integration.test_register import create_system


def attr(key: str, value: object) -> dict[str, object]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    return {"key": key, "value": {"stringValue": str(value)}}


def traces(service: str, n: int, start: int = 0, **extra: Any) -> dict[str, Any]:
    spans = []
    for i in range(start, start + n):
        group = "A" if i % 2 else "B"
        outcome = "approved" if (group == "A" or i % 5 == 0) else "declined"
        attrs = [
            attr("gen_ai.request.model", "gpt-4.1-mini"),
            attr("gen_ai.usage.input_tokens", 50),
            attr("annexa.decision_outcome", outcome),
            attr("annexa.group", group),
        ] + [attr(k, v) for k, v in extra.items()]
        spans.append(
            {
                "traceId": f"{i:032x}",
                "spanId": f"{i:016x}",
                "name": "decide",
                "startTimeUnixNano": "1700000000000000000",
                "endTimeUnixNano": "1700000000120000000",
                "attributes": attrs,
            }
        )
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [attr("service.name", service)]},
                "scopeSpans": [{"scope": {"name": "app"}, "spans": spans}],
            }
        ]
    }


async def api_key(client: AsyncClient, org: Org, *scopes: str) -> dict[str, str]:
    key = (
        await client.post(
            "/api-keys", json={"name": "otel", "scopes": list(scopes)}, headers=org.owner_headers
        )
    ).json()["key"]
    return {"Authorization": f"Bearer {key}"}


async def test_otlp_traces_become_evidence(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Loan Assistant")
    headers = await api_key(client, org, "evidence:write")

    sent = await client.post("/otlp/v1/traces", json=traces("loan assistant", 5), headers=headers)
    assert sent.status_code == 200 and sent.json() == {}
    replay = await client.post("/otlp/v1/traces", json=traces("loan assistant", 5), headers=headers)
    assert replay.json() == {}

    entries = (
        await client.get(f"/systems/{system['id']}/evidence", headers=org.owner_headers)
    ).json()
    items = entries["items"] if isinstance(entries, dict) else entries
    assert len(items) == 5
    assert {i["model"] for i in items} == {"gpt-4.1-mini"}

    by_id = traces("unknown-service", 2, start=100, **{"annexa.system_id": system["id"]})
    assert (await client.post("/otlp/v1/traces", json=by_id, headers=headers)).json() == {}

    unknown = await client.post(
        "/otlp/v1/traces", json=traces("nope", 3, start=200), headers=headers
    )
    partial = unknown.json()["partialSuccess"]
    assert partial["rejectedSpans"] == "3" and "annexa.system_id" in partial["errorMessage"]

    proto = await client.post(
        "/otlp/v1/traces",
        content=b"\x0a\x00",
        headers={**headers, "Content-Type": "application/x-protobuf"},
    )
    assert proto.status_code == 415
    bad = await client.post(
        "/otlp/v1/traces", content=b"{nope", headers={**headers, "Content-Type": "application/json"}
    )
    assert bad.status_code == 422

    reader = await api_key(client, org, "systems:read")
    denied = await client.post("/otlp/v1/traces", json=traces("loan assistant", 1), headers=reader)
    assert denied.status_code == 403


async def test_monitoring_report_and_alerts(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Loan Assistant")
    headers = await api_key(client, org, "evidence:write")
    await client.post("/otlp/v1/traces", json=traces("Loan Assistant", 60), headers=headers)
    url = f"/systems/{system['id']}/monitoring"

    report = (await client.get(url, headers=org.owner_headers)).json()
    assert report["last_7_days"] == 60 and report["weeks"][-1]["count"] == 60
    assert report["alerts"] == [] and report["groups"] == []

    saved = await client.put(
        url, json={"favourable_outcomes": ["approved"]}, headers=org.owner_headers
    )
    body = saved.json()
    assert body["favourable_outcomes"] == ["approved"]
    assert {g["group"] for g in body["groups"]} == {"A", "B"}
    assert [a["kind"] for a in body["alerts"]] == ["disparity"]

    first = await container.monitoring.check_all()
    second = await container.monitoring.check_all()
    assert first.alerted == 1 and second.alerted == 0
    events = (await client.get("/audit-events", headers=org.owner_headers)).json()
    items = events["items"] if isinstance(events, dict) else events
    assert sum(1 for e in items if e["action"] == "system.monitoring_alert") == 1

    token = await sign_in(client, "owner@acme.test")
    page = (await client.get(f"/console/systems/{system['id']}", headers=HTML)).text
    assert "Post-market monitoring" in page and "four-fifths" in page.lower()
    assert "received a favourable outcome" in page
    saved_console = await client.post(
        f"/console/systems/{system['id']}/monitoring",
        data={"csrf": token, "favourable": ["approved"], "extra": "granted"},
    )
    assert saved_console.status_code == 303
    after = (await client.get(url, headers=org.owner_headers)).json()
    assert after["favourable_outcomes"] == ["approved", "granted"]
