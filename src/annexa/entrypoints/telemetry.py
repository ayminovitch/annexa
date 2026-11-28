from typing import Any

import structlog
from fastapi import FastAPI

from annexa.config.settings import Settings

logger = structlog.get_logger()

SCRUBBED_HEADERS = frozenset({"authorization", "cookie", "x-annexa-signature-256", "set-cookie"})


def _scrub(event: Any, _hint: Any) -> Any:
    request = event.get("request") if isinstance(event, dict) else None
    if isinstance(request, dict):
        headers = request.get("headers")
        if isinstance(headers, dict):
            for name in list(headers):
                if name.lower() in SCRUBBED_HEADERS:
                    headers[name] = "[scrubbed]"
        request.pop("data", None)
        request.pop("cookies", None)
    return event


def setup_sentry(settings: Settings, *, component: str) -> bool:
    if settings.sentry_dsn is None:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("sentry_unavailable", hint="install the observability extra")
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn.get_secret_value(),
        environment=settings.environment,
        traces_sample_rate=0.0,
        before_send=_scrub,
        server_name=component,
    )
    return True


def setup_tracing(settings: Settings, *, service: str, app: FastAPI | None = None) -> bool:
    endpoint = settings.otel_exporter_otlp_endpoint
    if not endpoint:
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logger.warning("tracing_unavailable", hint="install the observability extra")
        return False
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": service, "deployment.environment": settings.environment}
        )
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    HTTPXClientInstrumentor().instrument()
    SQLAlchemyInstrumentor().instrument(enable_commenter=False)
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(
            app, excluded_urls="health,metrics,static", tracer_provider=provider
        )
    return True
