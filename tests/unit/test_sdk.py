import json

import httpx
import pytest

from annexa_sdk import (
    AnnexaClient,
    CreditCardRedactor,
    IbanRedactor,
    default_pipeline,
    trace_llm_call,
)


def test_card_redaction_requires_luhn() -> None:
    redactor = CreditCardRedactor()
    assert redactor.redact("card 4111 1111 1111 1111 ok") == "card [CARD] ok"
    assert redactor.redact("order 1234567890123456") == "order 1234567890123456"


def test_iban_redaction_checks_mod97() -> None:
    redactor = IbanRedactor()
    assert redactor.redact("pay DE89 3704 0044 0532 0130 00 now") == "pay [IBAN] now"
    assert redactor.redact("DE00 0000 0000 0000 0000 00") == "DE00 0000 0000 0000 0000 00"


def test_default_pipeline() -> None:
    text = "Mail jane.doe@example.com or call +33 6 12 34 56 78"
    assert default_pipeline().process(text) == "Mail [EMAIL] or call [PHONE]"


def test_trace_llm_call_redacts_response() -> None:
    with trace_llm_call("sys-1", "gpt", "my email is a@b.co") as call:
        call.record_response("reply to a@b.co", input_tokens=3, output_tokens=4)
    assert call.response_text == "reply to [EMAIL]"
    assert call.latency_ms >= 0


def test_trace_llm_call_reraises() -> None:
    with pytest.raises(RuntimeError), trace_llm_call("s", "m", "p"):
        raise RuntimeError("boom")


async def test_client_records_decision_with_idempotency_and_retries() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503)
        body = json.loads(request.content)
        assert body["payload"]["note"] == "contact [EMAIL]"
        return httpx.Response(
            201,
            json={"id": "e1", "sequence_no": 1, "entry_hash": "h", "deduplicated": False},
        )

    async with AnnexaClient(
        "https://annexa.test", "ank_x_y", transport=httpx.MockTransport(handler)
    ) as client:
        recorded = await client.record_decision(
            system_id="s",
            model="m",
            model_version="1",
            decision_outcome="approved",
            latency_ms=5,
            payload={"note": "contact a@b.co"},
            idempotency_key="key-123456",
        )
    assert recorded.sequence_no == 1
    assert len(calls) == 2
    assert {c.headers["Idempotency-Key"] for c in calls} == {"key-123456"}
    assert calls[0].headers["Authorization"] == "Bearer ank_x_y"


async def test_client_marks_media() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            content=b"marked-bytes",
            headers={"content-type": "image/png", "x-annexa-marking": "iptc,c2pa"},
        )

    async with AnnexaClient(
        "https://annexa.test", "ank_x_y", transport=httpx.MockTransport(handler)
    ) as client:
        marked = await client.mark_media(b"png", filename="a.png", edited=True, system_id="s1")
    assert marked.content == b"marked-bytes"
    assert marked.content_type == "image/png"
    assert marked.methods == ("iptc", "c2pa")
    body = seen[0].content
    assert seen[0].url.path == "/transparency/mark-media"
    assert b"compositeWithTrainedAlgorithmicMedia" in body and b"s1" in body
