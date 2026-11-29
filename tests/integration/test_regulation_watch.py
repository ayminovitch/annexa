from collections.abc import Awaitable, Callable

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from annexa.entrypoints.di import Container
from annexa.notifications.infrastructure.orm import OutboxMessageModel
from annexa.regulation.application.watch import WatchFetchError
from annexa.regulation.domain.watch import WatchSource
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in

GUIDELINES = WatchSource(
    key="guidelines",
    name="Commission guidelines",
    url="https://example.eu/guidelines",
    description="Guidelines on the AI Act.",
)
FAQ = WatchSource(
    key="faq", name="AI Office FAQ", url="https://example.eu/faq", description="Questions."
)


class FakeFetcher:
    def __init__(self) -> None:
        self.pages: dict[str, str] = {}
        self.broken: set[str] = set()

    async def fetch(self, url: str) -> str:
        if url in self.broken:
            raise WatchFetchError("The site returned HTTP 503.")
        return self.pages[url]


def page(*items: str) -> str:
    rows = "".join(f"<li>{item}</li>" for item in items)
    head = "<html><head><script>var t=1;</script></head>"
    return f"{head}<body><nav>Menu</nav><ul>{rows}</ul></body></html>"


@pytest.fixture
def fetcher(container: Container, monkeypatch: pytest.MonkeyPatch) -> FakeFetcher:
    fake = FakeFetcher()
    monkeypatch.setattr(container.regulation_watch, "_fetcher", fake)
    monkeypatch.setattr(container.regulation_watch, "_sources", (GUIDELINES, FAQ))
    return fake


async def test_changes_are_detected_recorded_and_broadcast(
    client: AsyncClient,
    container: Container,
    fetcher: FakeFetcher,
    make_org: Callable[[str], Awaitable[Org]],
) -> None:
    acme = await make_org("Acme")
    globex = await make_org("Globex")
    for org, events in ((acme, ["regulation.changed"]), (globex, ["system.approved"])):
        created = await client.post(
            "/integrations/notification-targets",
            json={
                "channel": "webhook",
                "destination": "https://hooks.example.com/annexa",
                "event_types": events,
            },
            headers=org.owner_headers,
        )
        assert created.status_code == 201, created.text

    fetcher.pages = {
        GUIDELINES.url: page("Guidelines on prohibited practices", "Guidelines on GPAI"),
        FAQ.url: page("What is an AI system?"),
    }
    first = await container.regulation_watch.check_all()
    assert (first.checked, first.changed, first.failed, first.notified) == (2, 0, 0, 0)

    fetcher.pages[GUIDELINES.url] = page(
        "Guidelines on prohibited practices", "Guidelines on high-risk classification"
    )
    fetcher.broken.add(FAQ.url)
    second = await container.regulation_watch.check_all()
    assert (second.changed, second.failed, second.notified) == (1, 1, 1)

    async with container.uow(bypass=True) as uow:
        queued = (await uow.session.scalars(select(OutboxMessageModel))).all()
    assert len(queued) == 1
    assert str(queued[0].tenant_id) == acme.tenant_id
    assert queued[0].payload["added"] == ["Guidelines on high-risk classification"]
    assert queued[0].payload["removed"] == ["Guidelines on GPAI"]

    third = await container.regulation_watch.check_all()
    assert third.changed == 0

    watch = (await client.get("/regulation/watch", headers=globex.owner_headers)).json()
    sources = {s["key"]: s for s in watch["sources"]}
    assert sources["faq"]["last_error"] == "The site returned HTTP 503."
    assert sources["guidelines"]["last_error"] is None
    assert len(watch["changes"]) == 1
    assert watch["changes"][0]["name"] == "Commission guidelines"
    assert "Menu" not in str(watch)

    await sign_in(client, "owner@acme.test")
    overview = (await client.get("/console", headers=HTML)).text
    assert "1 AI Act source changed in the last two weeks" in overview
    detail = (await client.get("/console/regulation-watch", headers=HTML)).text
    assert "Guidelines on high-risk classification" in detail
    assert "Couldn&#39;t read the page" in detail or "Couldn't read the page" in detail


async def test_the_bundled_sources_load(container: Container) -> None:
    keys = {s.key for s in container.regulation_watch.sources}
    assert {"eurlex-ai-act", "service-desk-resources", "cen-cenelec-ai"} <= keys
