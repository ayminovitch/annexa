import json

import httpx
from pydantic import SecretStr

from annexa.config.settings import Settings
from annexa.entrypoints.di import build_language_models
from annexa.shared.infrastructure.llm.anthropic import AnthropicProvider
from annexa.shared.infrastructure.llm.common import DisabledLLMProvider
from annexa.shared.infrastructure.llm.openai_compatible import OpenAICompatibleProvider
from annexa.shared.infrastructure.metrics import InstrumentedEmbeddings


async def test_anthropic_json_uses_forced_tool() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.update(body)
        seen["key"] = request.headers["x-api-key"]
        return httpx.Response(
            200,
            json={"content": [{"type": "tool_use", "name": "submit_result", "input": {"a": 1}}]},
        )

    provider = AnthropicProvider(
        api_key="k", model="m", timeout_seconds=5, transport=httpx.MockTransport(handler)
    )
    result = await provider.generate_json("p", schema={"type": "object"}, system="s")
    assert result == {"a": 1}
    assert seen["tool_choice"] == {"type": "tool", "name": "submit_result"}
    assert seen["system"] == "s" and seen["key"] == "k"


async def test_anthropic_stream_yields_text_deltas() -> None:
    events = [
        {"type": "message_start"},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "lo"}},
        {"type": "message_stop"},
    ]
    stream = "".join(f"event: x\ndata: {json.dumps(e)}\n\n" for e in events)
    provider = AnthropicProvider(
        api_key="k",
        model="m",
        timeout_seconds=5,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=stream)),
    )
    assert [t async for t in provider.stream_text("p")] == ["Hel", "lo"]


async def test_openrouter_sends_attribution_headers_and_dimensions() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [3.0, 4.0]}]})

    provider = OpenAICompatibleProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="k",
        model="m",
        embedding_model="openai/text-embedding-3-small",
        dimensions=768,
        timeout_seconds=5,
        name="openrouter",
        extra_headers={"X-Title": "Annexa"},
        transport=httpx.MockTransport(handler),
    )
    vector = await provider.embed_query("x")
    assert vector == [0.6, 0.8]
    assert seen[0].headers["X-Title"] == "Annexa"
    assert json.loads(seen[0].content)["dimensions"] == 768


def test_provider_selection() -> None:
    openrouter = build_language_models(
        Settings(llm_provider="openrouter", openrouter_api_key=SecretStr("k"))
    )
    assert openrouter.llm.name == "openrouter"
    assert isinstance(openrouter.embeddings, InstrumentedEmbeddings)
    assert isinstance(openrouter.embeddings.inner, OpenAICompatibleProvider)

    anthropic = build_language_models(
        Settings(
            llm_provider="anthropic",
            anthropic_api_key=SecretStr("k"),
            embedding_provider="openrouter",
            openrouter_api_key=SecretStr("k"),
        )
    )
    assert anthropic.llm.name == "anthropic"
    assert isinstance(anthropic.embeddings, InstrumentedEmbeddings)
    assert isinstance(anthropic.embeddings.inner, OpenAICompatibleProvider)

    no_key = build_language_models(Settings(llm_provider="gemini"))
    assert isinstance(no_key.llm, DisabledLLMProvider)
