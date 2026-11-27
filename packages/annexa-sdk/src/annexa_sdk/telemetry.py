import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from annexa_sdk.redaction import PIIPipeline, default_pipeline

tracer = trace.get_tracer("annexa.sdk")


@dataclass
class LLMCall:
    span: Span
    pipeline: PIIPipeline
    started: float = field(default_factory=time.perf_counter)
    input_tokens: int = 0
    output_tokens: int = 0
    response_text: str | None = None

    def record_response(self, text: str, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.response_text = self.pipeline.process(text)
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
        self.span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
        self.span.set_attribute("annexa.response.redacted", self.response_text)

    @property
    def latency_ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)


@contextmanager
def trace_llm_call(
    system_id: str,
    model: str,
    prompt: str,
    *,
    provider: str = "unknown",
    operation: str = "chat",
    pipeline: PIIPipeline | None = None,
    record_prompt: bool = True,
) -> Iterator[LLMCall]:
    active = pipeline or default_pipeline()
    with tracer.start_as_current_span(f"{operation} {model}") as span:
        span.set_attribute("gen_ai.operation.name", operation)
        span.set_attribute("gen_ai.system", provider)
        span.set_attribute("gen_ai.request.model", model)
        span.set_attribute("annexa.system_id", system_id)
        if record_prompt:
            span.set_attribute("annexa.prompt.redacted", active.process(prompt))
        call = LLMCall(span=span, pipeline=active)
        try:
            yield call
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise
        finally:
            span.set_attribute("annexa.latency_ms", call.latency_ms)
