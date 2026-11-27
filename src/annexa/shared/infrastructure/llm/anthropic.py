import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float,
        base_url: str = "https://api.anthropic.com",
        max_tokens: int = 2048,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={
                "x-api-key": api_key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )
        self._model = model
        self._max_tokens = max_tokens

    async def aclose(self) -> None:
        await self._client.aclose()

    def _body(self, prompt: str, system: str | None, **extra: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "messages": [{"role": "user", "content": prompt}],
            **extra,
        }
        if system:
            body["system"] = system
        return body

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str:
        response = await self._client.post("/v1/messages", json=self._body(prompt, system))
        response.raise_for_status()
        return "".join(
            block.get("text", "")
            for block in response.json().get("content", [])
            if block.get("type") == "text"
        )

    async def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]:
        async with self._client.stream(
            "POST", "/v1/messages", json=self._body(prompt, system, stream=True)
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:].strip())
                if event.get("type") == "content_block_delta":
                    delta = event.get("delta", {})
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield delta["text"]
                elif event.get("type") == "message_stop":
                    return

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        response = await self._client.post(
            "/v1/messages",
            json=self._body(
                prompt,
                system,
                temperature=0,
                tools=[
                    {
                        "name": "submit_result",
                        "description": "Submit the structured result.",
                        "input_schema": schema,
                    }
                ],
                tool_choice={"type": "tool", "name": "submit_result"},
            ),
        )
        response.raise_for_status()
        for block in response.json().get("content", []):
            if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                result: dict[str, Any] = block["input"]
                return result
        raise ValueError("Model did not return the structured result")
