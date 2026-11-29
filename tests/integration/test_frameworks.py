import csv
import io
from collections.abc import Awaitable, Callable

from httpx import AsyncClient

from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in
from tests.integration.test_register import create_system


async def test_framework_reports_follow_the_register(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    empty = (await client.get("/frameworks/nist-ai-rmf", headers=org.owner_headers)).json()
    statuses = {c["id"]: c["status"] for c in empty["controls"]}
    assert statuses["MAP 1"] == "gap"

    await create_system(client, org.owner_headers, name="Ava")
    listing = await client.get("/frameworks", headers=org.owner_headers)
    assert listing.status_code == 200
    assert [f["key"] for f in listing.json()] == ["iso-42001", "nist-ai-rmf", "gdpr"]

    report = (await client.get("/frameworks/nist-ai-rmf", headers=org.owner_headers)).json()
    controls = {c["id"]: c for c in report["controls"]}
    assert controls["MAP 1"]["status"] == "evidenced"
    assert controls["MAP 2"]["status"] == "gap"
    assert controls["GOVERN 3"]["status"] == "outside"
    assert controls["MAP 1"]["signals"][0]["detail"] == "1 AI system in the register."
    assert sum(report["counts"].values()) == 19

    sheet = await client.get(
        "/frameworks/iso-42001", params={"format": "csv"}, headers=org.owner_headers
    )
    assert sheet.status_code == 200
    assert sheet.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(sheet.text)))
    assert rows[0][:4] == ["Control", "Title", "Group", "Status"]
    assert len(rows) == 39
    assert rows[1][0] == "A.2.2" and rows[1][3] == "Outside Annexa"

    assert (await client.get("/frameworks/sox", headers=org.owner_headers)).status_code == 404
    assert (await client.get("/frameworks")).status_code == 401


async def test_console_frameworks_page(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    await sign_in(client, "owner@acme.test")
    page = await client.get("/console/frameworks", headers=HTML)
    assert page.status_code == 200
    assert (
        'ISO/IEC 42001 <span class="version">2023</span>' in page.text
        and "A.10.4 Customers" in page.text
    )
    assert 'href="/console/frameworks"' in page.text

    gdpr = (await client.get("/console/frameworks?framework=gdpr", headers=HTML)).text
    assert "Art. 35 Data protection impact assessment" in gdpr
    assert "can't cover all of it" in gdpr

    unknown = await client.get("/console/frameworks?framework=nope", headers=HTML)
    assert 'ISO/IEC 42001 <span class="version">2023</span>' in unknown.text

    sheet = await client.get("/console/frameworks/gdpr.csv")
    assert sheet.status_code == 200 and "Art. 22" in sheet.text
