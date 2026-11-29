from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from annexa.compliance.domain.media import MAX_MEDIA_BYTES
from annexa.entrypoints.di import Container
from annexa.entrypoints.http import console_support
from annexa.entrypoints.http.errors import install_error_handlers
from annexa.entrypoints.http.middleware import RequestContextMiddleware
from annexa.entrypoints.http.routes import (
    audit_packs,
    compliance,
    console,
    dashboard,
    evidence,
    frameworks,
    health,
    identity,
    integrations,
    literacy,
    metrics,
    monitoring,
    regulation,
    supplier_portal,
    suppliers,
    systems,
    transparency,
    trust,
)
from annexa.entrypoints.http.routes.audit_packs import MAX_UPLOAD_BYTES, PACK_UPLOAD_PATHS
from annexa.entrypoints.http.routes.monitoring import MAX_OTLP_BYTES, OTLP_PATHS
from annexa.entrypoints.http.routes.transparency import MEDIA_UPLOAD_PATHS
from annexa.entrypoints.paths import STATIC_DIR
from annexa.entrypoints.telemetry import setup_sentry, setup_tracing
from annexa.shared.infrastructure.logging import setup_logging

try:
    VERSION = version("annexa")
except PackageNotFoundError:
    VERSION = "0.0.0"


def create_app(container_factory: Callable[[], Container] = Container) -> FastAPI:
    container = container_factory()
    settings = container.settings
    setup_logging(settings.log_level, json=settings.environment != "development")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        yield
        await container.aclose()

    app = FastAPI(
        title="Annexa API",
        description="EU AI Act compliance as code.",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.state.container = container
    install_error_handlers(app)
    console_support.install(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
    app.add_middleware(
        RequestContextMiddleware,
        max_body_bytes=settings.max_request_bytes,
        hsts=settings.is_production,
        upload_limits={
            **{path: MAX_MEDIA_BYTES for path in MEDIA_UPLOAD_PATHS},
            **{path: MAX_OTLP_BYTES for path in OTLP_PATHS},
            **{path: MAX_UPLOAD_BYTES for path in PACK_UPLOAD_PATHS},
        },
    )
    for module in (
        health,
        identity,
        systems,
        evidence,
        regulation,
        integrations,
        compliance,
        console,
        dashboard,
        metrics,
        transparency,
        suppliers,
        supplier_portal,
        trust,
        literacy,
        monitoring,
        audit_packs,
        frameworks,
    ):
        app.include_router(module.router)
    app.include_router(trust.public_router)
    app.include_router(literacy.public_router)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    setup_sentry(settings, component="api")
    setup_tracing(settings, service="annexa-api", app=app)
    return app
