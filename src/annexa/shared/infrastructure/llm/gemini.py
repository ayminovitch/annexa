import json
from collections.abc import AsyncIterator
from typing import Any, cast

from google import genai
from google.genai import types

from annexa.shared.infrastructure.llm.common import normalise


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        embedding_model: str,
        dimensions: int,
        timeout_seconds: float,
    ) -> None:
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        )
        self._model = model
        self._embedding_model = embedding_model
        self._dimensions = dimensions

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def _config(self, system: str | None, **extra: Any) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(system_instruction=system, **extra)

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str:
        response = await self._client.aio.models.generate_content(
            model=self._model, contents=prompt, config=self._config(system)
        )
        return response.text or ""

    async def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]:
        stream = await self._client.aio.models.generate_content_stream(
            model=self._model, contents=prompt, config=self._config(system)
        )
        async for chunk in stream:
            if chunk.text:
                yield chunk.text

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=prompt,
            config=self._config(
                system,
                response_mime_type="application/json",
                response_json_schema=schema,
                temperature=0,
            ),
        )
        parsed = json.loads(response.text or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("Model did not return a JSON object")
        return parsed

    async def _embed(self, texts: list[str], task: str) -> list[list[float]]:
        contents = cast(types.ContentListUnion, list(texts))
        response = await self._client.aio.models.embed_content(
            model=self._embedding_model,
            contents=contents,
            config=types.EmbedContentConfig(task_type=task, output_dimensionality=self._dimensions),
        )
        return [normalise(list(e.values or [])) for e in response.embeddings or []]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, "RETRIEVAL_DOCUMENT")

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text], "RETRIEVAL_QUERY"))[0]
