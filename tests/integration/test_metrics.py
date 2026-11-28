from collections.abc import Awaitable, Callable

from httpx import AsyncClient
from pydantic import SecretStr

from annexa.entrypoints.di import Container
from tests.integration.conftest import Org


async def test_metrics_require_token_and_expose_red_and_business_gauges(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    container.settings = container.settings.model_copy(
        update={"metrics_token": SecretStr("scrape-token-for-tests")}
    )
    org = await make_org("Acme")
    await client.get("/systems", headers=org.owner_headers)
    assert (await client.get("/metrics")).status_code == 401
    wrong = await client.get("/metrics", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401
    response = await client.get(
        "/metrics", headers={"Authorization": "Bearer scrape-token-for-tests"}
    )
    assert response.status_code == 200
    body = response.text
    assert 'annexa_http_requests_total{method="GET",route="/systems",status="200"}' in body
    assert "annexa_outbox_pending_messages" in body
    assert "annexa_incidents_overdue 0.0" in body
