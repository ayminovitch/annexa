import uuid
from datetime import UTC, datetime

import pytest
import respx

from annexa.entrypoints.worker import (
    _init_worker_process,
    _runtime,
    _shutdown_worker_process,
)
from annexa.notifications.domain.outbox import (
    NotificationChannel,
    OutboxMessage,
)
from annexa.notifications.infrastructure.orm import (
    HttpNotificationSender,
    validate_webhook_url,
)
from annexa.shared.domain.ids import OutboxId, TenantId


def _sample_message(recipient: str) -> OutboxMessage:
    now = datetime(2026, 11, 27, 10, 0, 0, tzinfo=UTC)
    return OutboxMessage(
        id=OutboxId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        event_type="drift.detected",
        channel=NotificationChannel.SLACK,
        recipient=recipient,
        payload={"system": "HR Screener", "pr": 42},
        next_attempt_at=now,
        created_at=now,
    )


@pytest.mark.asyncio
async def test_http_notification_sender_posts_to_https_webhook() -> None:
    url = "https://hooks.slack.com/services/T00/B00/XXX"
    sender = HttpNotificationSender()

    with respx.mock:
        route = respx.post(url).respond(200, json={"ok": True})
        await sender.send(_sample_message(url))

    assert route.called
    assert route.call_count == 1


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://hooks.slack.com/services/T00/B00/XXX",
        "https://127.0.0.1/admin",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/internal",
        "https://localhost/webhook",
    ],
)
def test_validate_webhook_url_blocks_ssrf_targets(unsafe_url: str) -> None:
    with pytest.raises(ValueError):
        validate_webhook_url(unsafe_url)


def test_worker_process_init_creates_loop_and_engine() -> None:
    _init_worker_process()
    try:
        assert _runtime.loop is not None
        assert _runtime.engine is not None
        assert _runtime.session_factory is not None
    finally:
        _shutdown_worker_process()


def test_worker_process_shutdown_clears_runtime() -> None:
    _init_worker_process()
    _shutdown_worker_process()

    assert _runtime.loop is None
    assert _runtime.engine is None
    assert _runtime.session_factory is None
    