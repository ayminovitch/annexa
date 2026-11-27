import math
from collections.abc import AsyncIterator
from typing import Any

from annexa.shared.domain.exceptions import ServiceMisconfiguredError


def normalise(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        return vector
    return [v / norm for v in vector]


class LLMUnavailableError(ServiceMisconfiguredError):
    code = "LLM_NOT_CONFIGURED"
    title = "Language model not configured"

    def __init__(self) -> None:
        super().__init__("No language model is configured. Set LLM_PROVIDER and its API key.")


class DisabledLLMProvider:
    name = "disabled"
    dimensions = 768

    async def generate_text(self, prompt: str, *, system: str | None = None) -> str:
        raise LLMUnavailableError()

    def stream_text(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]:
        raise LLMUnavailableError()

    async def generate_json(
        self, prompt: str, *, schema: dict[str, Any], system: str | None = None
    ) -> dict[str, Any]:
        raise LLMUnavailableError()

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise LLMUnavailableError()

    async def embed_query(self, text: str) -> list[float]:
        raise LLMUnavailableError()
