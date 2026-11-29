import io
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from httpx import AsyncClient
from PIL import Image

from annexa.compliance.domain.media import inspect_media
from annexa.compliance.infrastructure.c2pa_signer import C2paSigner, make_test_certificate
from annexa.entrypoints.di import Container
from annexa.identity.domain.entities import Role
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in
from tests.integration.test_register import create_system

CHATBOT = {
    "interacts_with_people": True,
    "disclosed_at_first_interaction": True,
    "disclosure_text": "Hi, I'm Ava, an AI assistant for Acme.",
}


async def put(
    client: AsyncClient, headers: dict[str, str], system_id: str, version: int, **answers: Any
) -> Any:
    return await client.put(
        f"/systems/{system_id}/transparency",
        json={"expected_version": version, "answers": answers},
        headers=headers,
    )


async def test_answers_round_trip_with_optimistic_locking(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    url = f"/systems/{system['id']}/transparency"

    empty = (await client.get(url, headers=org.owner_headers)).json()
    assert empty["version"] == 0 and empty["gaps"] == 0

    saved = await put(client, org.owner_headers, system["id"], 0, **CHATBOT)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["version"] == 1
    statuses = {f["paragraph"]: f["status"] for f in body["findings"]}
    assert statuses["Article 50(1)"] == "met"
    assert statuses["Article 50(5)"] == "gap"
    assert body["gaps"] == 1

    stale = await put(client, org.owner_headers, system["id"], 0, accessible_format=True)
    assert stale.status_code == 409
    assert stale.headers["content-type"].startswith("application/problem+json")

    invalid = await put(
        client, org.owner_headers, system["id"], 1, interaction_obvious=True, obvious_rationale="x"
    )
    assert invalid.status_code == 422

    again = await put(client, org.owner_headers, system["id"], 1, **CHATBOT, accessible_format=True)
    assert again.json()["gaps"] == 0

    events = (await client.get("/audit-events", headers=org.owner_headers)).json()
    kinds = [e["action"] for e in (events["items"] if isinstance(events, dict) else events)]
    assert kinds.count("system.transparency_updated") == 2


async def test_profiles_are_isolated_between_tenants(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    acme = await make_org("Acme")
    rival = await make_org("Rival")
    system = await create_system(client, acme.owner_headers)
    await put(client, acme.owner_headers, system["id"], 0, **CHATBOT)

    url = f"/systems/{system['id']}/transparency"
    assert (await client.get(url, headers=rival.owner_headers)).status_code == 404
    assert (await put(client, rival.owner_headers, system["id"], 1, **CHATBOT)).status_code == 404


async def test_auditors_can_read_but_not_answer(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    auditor = await make_user(org, Role.AUDITOR)
    assert (
        await client.get(f"/systems/{system['id']}/transparency", headers=auditor)
    ).status_code == 200
    assert (await put(client, auditor, system["id"], 0, **CHATBOT)).status_code == 403


async def test_notices_and_checks(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Ava")
    await put(client, org.owner_headers, system["id"], 0, interacts_with_people=True)

    notices = await client.get(
        f"/systems/{system['id']}/transparency/notices",
        params={"language": "fr"},
        headers=org.owner_headers,
    )
    assert notices.status_code == 200
    first = notices.json()[0]
    assert first["key"] == "chat_first_message"
    assert "Ava" in first["text"] and "Acme" in first["text"]

    good = await client.post(
        "/transparency/check-disclosure", json={"text": first["text"]}, headers=org.owner_headers
    )
    assert good.json()["passes"] is True
    bad = await client.post(
        "/transparency/check-disclosure",
        json={"text": "Hello, I'm Sam from Acme."},
        headers=org.owner_headers,
    )
    assert bad.json()["passes"] is False

    marked = b"\xff\xd8\xff\xe0jumb c2pa digitalsourcetype/trainedAlgorithmicMedia"
    inspected = await client.post(
        "/transparency/inspect-media",
        files={"file": ("output.jpg", marked, "image/jpeg")},
        headers=org.owner_headers,
    )
    assert inspected.status_code == 200, inspected.text
    assert inspected.json()["machine_readable_marking"] is True
    assert inspected.json()["filename"] == "output.jpg"


async def test_media_upload_limit(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    too_big = b"\x00" * (25 * 1024 * 1024 + 1)
    response = await client.post(
        "/transparency/inspect-media",
        files={"file": ("big.bin", too_big, "application/octet-stream")},
        headers=org.owner_headers,
    )
    assert response.status_code == 413


async def test_tenant_export_includes_profiles(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    await put(client, org.owner_headers, system["id"], 0, **CHATBOT)
    export = await client.get("/tenant/export", headers=org.owner_headers)
    assert export.status_code == 200, export.text
    lines = [json.loads(line) for line in export.text.splitlines() if line]
    profiles = [line for line in lines if line.get("type") == "transparency_profile"]
    assert len(profiles) == 1
    assert profiles[0]["data"]["disclosure_text"] == CHATBOT["disclosure_text"]


async def test_console_transparency_workflow(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Ava")
    token = await sign_in(client, "owner@acme.test")
    detail_url = f"/console/systems/{system['id']}"

    detail = (await client.get(detail_url, headers=HTML)).text
    assert "Transparency under Article 50" in detail and "Not assessed yet" in detail

    page_url = f"{detail_url}/transparency"
    page = await client.get(page_url, headers=HTML)
    assert page.status_code == 200
    assert 'name="version" value="0"' in page.text

    saved = await client.post(
        page_url,
        data={
            "csrf": token,
            "version": "0",
            "interacts_with_people": "on",
            "generates_synthetic_content": "on",
            "content_types": ["image", "text"],
            "marking_method": "none",
        },
    )
    assert saved.status_code == 303, saved.text
    after = (await client.get(page_url, headers=HTML)).text
    assert "Action needed" in after
    assert "Ready-to-use wording" in after and "Ava" in after
    assert 'name="version" value="1"' in after

    stale = await client.post(page_url, data={"csrf": token, "version": "0"})
    assert stale.status_code == 303
    assert "changed" in (await client.get(page_url, headers=HTML)).text.lower()

    french = (await client.get(page_url, params={"language": "fr"}, headers=HTML)).text
    assert 'lang="fr"' in french

    checked = await client.post(
        f"{page_url}/check", data={"csrf": token, "text": "Hello, I'm Sam from Acme."}
    )
    assert checked.status_code == 200
    assert "Nothing in the text tells the user" in checked.text

    inspected = await client.post(
        "/console/transparency/inspect-media",
        data={"csrf": token, "system_id": system["id"]},
        files={"file": ("plain.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, "image/png")},
    )
    assert inspected.status_code == 200, inspected.text
    assert "No C2PA manifest" in inspected.text
    assert re.search(r"plain\.png · png", inspected.text)

    overview = (await client.get(detail_url, headers=HTML)).text
    assert "duties need action." in overview


async def test_console_guides_a_new_organisation(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    token = await sign_in(client, "owner@acme.test")

    first = (await client.get("/console/systems", headers=HTML)).text
    assert "Getting started" in first and "0 of 6 done" in first
    assert "Fill in an example" in first

    await client.post(
        "/console/systems",
        data={"csrf": token, "name": "Ava", "description": "Chat assistant for customers."},
    )
    second = (await client.get("/console/systems", headers=HTML)).text
    assert "1 of 6 done" in second and "Open the system" in second

    hidden = await client.post("/console/onboarding/hide", data={"csrf": token})
    assert hidden.status_code == 303
    assert "Getting started" not in (await client.get("/console/systems", headers=HTML)).text


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 120, 60)).save(buffer, format="PNG")
    return buffer.getvalue()


async def test_mark_media_adds_iptc_without_a_signing_certificate(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Ava")
    assert not container.marking.c2pa_enabled

    marked = await client.post(
        "/transparency/mark-media",
        data={"source": "compositeWithTrainedAlgorithmicMedia", "system_id": system["id"]},
        files={"file": ("Hero Banner.png", png(), "image/png")},
        headers=org.owner_headers,
    )
    assert marked.status_code == 200, marked.text
    assert marked.headers["content-type"] == "image/png"
    assert marked.headers["x-annexa-marking"] == "iptc"
    assert "hero-banner-marked.png" in marked.headers["content-disposition"]
    assert b"Ava (Acme)" in marked.content
    found = inspect_media(marked.content)
    assert found.ai_source_type == "compositeWithTrainedAlgorithmicMedia"

    audio = await client.post(
        "/transparency/mark-media",
        files={"file": ("voice.wav", b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 32, "audio/wav")},
        headers=org.owner_headers,
    )
    assert audio.status_code == 415
    assert "signing certificate" in audio.json()["detail"]

    missing = await client.post(
        "/transparency/mark-media",
        data={"system_id": "00000000-0000-0000-0000-000000000000"},
        files={"file": ("a.png", png(), "image/png")},
        headers=org.owner_headers,
    )
    assert missing.status_code == 404

    auditor = await make_user(org, Role.AUDITOR)
    denied = await client.post(
        "/transparency/mark-media",
        files={"file": ("a.png", png(), "image/png")},
        headers=auditor,
    )
    assert denied.status_code == 403


async def test_mark_media_signs_content_credentials(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain, key = make_test_certificate("Acme Test")
    monkeypatch.setattr(
        container.marking, "_signer", C2paSigner(certificate_chain=chain, private_key=key)
    )
    org = await make_org("Acme")
    marked = await client.post(
        "/transparency/mark-media",
        files={"file": ("cover.png", png(), "image/png")},
        headers=org.owner_headers,
    )
    assert marked.status_code == 200, marked.text
    assert marked.headers["x-annexa-marking"] == "iptc,c2pa"
    found = inspect_media(marked.content)
    assert found.c2pa_manifest
    assert found.ai_source_type == "trainedAlgorithmicMedia"


async def test_console_marks_a_generated_file(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, name="Ava")
    token = await sign_in(client, "owner@acme.test")
    page_url = f"/console/systems/{system['id']}/transparency"
    page = (await client.get(page_url, headers=HTML)).text
    assert "Mark a generated file" in page

    marked = await client.post(
        "/console/transparency/mark-media",
        data={"csrf": token, "system_id": system["id"], "source": "trainedAlgorithmicMedia"},
        files={"file": ("poster.png", png(), "image/png")},
    )
    assert marked.status_code == 200, marked.text
    assert inspect_media(marked.content).ai_source_type == "trainedAlgorithmicMedia"

    refused = await client.post(
        "/console/transparency/mark-media",
        data={"csrf": token, "system_id": system["id"], "source": "trainedAlgorithmicMedia"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert refused.status_code == 303
    assert refused.headers["location"].endswith("/transparency#mark-title")
    after = (await client.get(page_url, headers=HTML)).text
    assert "IPTC metadata to JPEG and PNG" in after

    forged = await client.post(
        "/console/transparency/mark-media",
        data={"csrf": "wrong", "system_id": system["id"]},
        files={"file": ("poster.png", png(), "image/png")},
    )
    assert forged.status_code in (400, 403)


async def test_disclosure_component_is_served(client: AsyncClient) -> None:
    served = await client.get("/static/ai-disclosure.js")
    assert served.status_code == 200
    assert "ai-disclosure" in served.text
