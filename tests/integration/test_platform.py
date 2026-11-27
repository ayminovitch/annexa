from httpx import AsyncClient

from annexa.entrypoints.di import Container


async def test_validation_errors_are_problem_json(client: AsyncClient) -> None:
    response = await client.post("/auth/token", json={"email": "x"})
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert body["errors"][0]["location"] == "body.password"


async def test_unknown_route_is_problem_json_with_request_id(client: AsyncClient) -> None:
    response = await client.get("/nope", headers={"X-Request-ID": "req-12345678"})
    assert response.status_code == 404
    assert response.json()["request_id"] == "req-12345678"
    assert response.headers["x-request-id"] == "req-12345678"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


async def test_oversized_body_is_rejected(client: AsyncClient, container: Container) -> None:
    body = b"x" * (container.settings.max_request_bytes + 1)
    response = await client.post(
        "/auth/token", content=body, headers={"content-type": "application/json"}
    )
    assert response.status_code == 413


async def test_missing_token_is_401(client: AsyncClient) -> None:
    response = await client.get("/systems")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_health_endpoints(client: AsyncClient) -> None:
    assert (await client.get("/health")).json()["status"] == "ok"
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok", "redis": "ok"}


async def test_dashboard_renders_and_escapes(client: AsyncClient) -> None:
    page = await client.get("/dashboard")
    assert page.status_code == 200
    assert "NordHR GmbH" in page.text and "Candidate Screener" in page.text
    partial = await client.post(
        "/dashboard/classify",
        data={"description": "Ranks job candidates <script>alert(1)</script>"},
    )
    assert partial.status_code == 200
    assert 'data-tier="high_risk"' in partial.text
    assert "<script>alert(1)</script>" not in partial.text
    assert "OBL-HR-QMS" in partial.text


async def test_dashboard_can_be_disabled(client: AsyncClient, container: Container) -> None:
    container.settings.dashboard_demo_enabled = False
    assert (await client.get("/dashboard")).status_code == 404
