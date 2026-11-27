from collections.abc import AsyncIterator
from typing import Any, Protocol


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str: ...

    def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]: ...

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]: ...


class EmbeddingProvider(Protocol):
    @property
    def dimensions(self) -> int: ...

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...
