import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from annexa.shared.infrastructure.llm.common import normalise


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        embedding_model: str,
        dimensions: int,
        timeout_seconds: float,
        name: str = "openai_compatible",
        extra_headers: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}", **(extra_headers or {})},
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )
        self._model = model
        self._embedding_model = embedding_model
        self._dimensions = dimensions

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _messages(prompt: str, system: str | None) -> list[dict[str, str]]:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        return messages

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str:
        response = await self._client.post(
            "/chat/completions",
            json={"model": self._model, "messages": self._messages(prompt, system)},
        )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"].get("content") or "")

    async def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]:
        async with self._client.stream(
            "POST",
            "/chat/completions",
            json={
                "model": self._model,
                "messages": self._messages(prompt, system),
                "stream": True,
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                choices = json.loads(data).get("choices") or []
                if choices:
                    delta = choices[0].get("delta", {}).get("content")
                    if delta:
                        yield delta

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        response = await self._client.post(
            "/chat/completions",
            json={
                "model": self._model,
                "messages": self._messages(prompt, system),
                "temperature": 0,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "result",
                        "schema": schema,
                        "strict": False,
                    },
                },
            },
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"].get("content") or "{}"
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError("Model did not return a JSON object")
        return parsed

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        response = await self._client.post(
            "/embeddings",
            json={
                "model": self._embedding_model,
                "input": texts,
                "dimensions": self._dimensions,
            },
        )
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda d: d["index"])
        return [normalise([float(v) for v in d["embedding"]]) for d in data]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts)

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text]))[0]
