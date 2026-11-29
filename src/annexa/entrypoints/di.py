from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version

from redis.asyncio import Redis

from annexa.assessment.application.keyword_classifier import KeywordClassifier
from annexa.assessment.application.llm_classifier import LlmClassifier
from annexa.assessment.application.services import RegisterService
from annexa.assessment.domain.ports import UseCaseClassifier
from annexa.compliance.application.frameworks import FrameworkService
from annexa.compliance.application.home import HomeService
from annexa.compliance.application.literacy import LiteracyService
from annexa.compliance.application.marking import ContentCredentialSigner, MarkingService
from annexa.compliance.application.monitoring import MonitoringService
from annexa.compliance.application.services import ComplianceService
from annexa.compliance.application.slack_approvals import SlackApprovalService
from annexa.compliance.application.suppliers import SupplierService
from annexa.compliance.application.transparency import TransparencyService
from annexa.compliance.application.trust import TrustService
from annexa.compliance.infrastructure.c2pa_signer import C2paSigner, read_pem
from annexa.compliance.infrastructure.catalog import load_catalog
from annexa.compliance.infrastructure.frameworks import load_frameworks
from annexa.config.settings import Settings, get_settings
from annexa.documents.application.service import DocumentService
from annexa.drift.application.service import DriftService, WebhookSecrets
from annexa.drift.infrastructure.github import GitHubPullRequestReporter
from annexa.entrypoints.dashboard_view import TIER_LABELS
from annexa.entrypoints.uow import AppUnitOfWork
from annexa.evidence.application.service import EvidenceLedgerService
from annexa.identity.application.oidc import OidcService
from annexa.identity.application.security import TokenSettings
from annexa.identity.application.services import AuthService, IdentityAdminService
from annexa.identity.domain.entities import Principal
from annexa.identity.infrastructure.oidc import HttpOidcClient
from annexa.identity.infrastructure.orm import FernetSecretCipher
from annexa.notifications.application.outbox import (
    NotificationTargetService,
    OutboxRelayService,
    broadcast,
)
from annexa.notifications.domain.outbox import NotificationTarget
from annexa.notifications.infrastructure.senders import (
    ChannelRouter,
    HttpNotificationSender,
    SmtpConfig,
    SmtpNotificationSender,
)
from annexa.notifications.infrastructure.slack_app import SlackAppSender, SlackClient
from annexa.notifications.infrastructure.tickets import TicketSender
from annexa.regulation.application.services import RegulationService
from annexa.regulation.application.watch import RegulationWatchService
from annexa.regulation.infrastructure.orm import EMBEDDING_DIMENSIONS
from annexa.regulation.infrastructure.watch import HttpPageFetcher, load_watch_sources
from annexa.rules.application.engine import load_rulepack
from annexa.rules.domain.models import RulePack
from annexa.shared.application.llm import EmbeddingProvider, LLMProvider
from annexa.shared.application.ratelimit import RateLimiter
from annexa.shared.domain.ids import NotificationTargetId, TenantId
from annexa.shared.domain.time import Clock, SystemClock
from annexa.shared.infrastructure.database import Database
from annexa.shared.infrastructure.llm.anthropic import AnthropicProvider
from annexa.shared.infrastructure.llm.common import DisabledLLMProvider
from annexa.shared.infrastructure.llm.gemini import GeminiProvider
from annexa.shared.infrastructure.llm.openai_compatible import OpenAICompatibleProvider
from annexa.shared.infrastructure.metrics import InstrumentedEmbeddings, InstrumentedLLM
from annexa.shared.infrastructure.ratelimit import RedisRateLimiter
from annexa.shared.infrastructure.signing import Ed25519Signer


@dataclass
class LanguageModels:
    llm: LLMProvider
    embeddings: EmbeddingProvider


def _openai_like(settings: Settings, kind: str) -> OpenAICompatibleProvider | None:
    if kind == "openrouter" and settings.openrouter_api_key is not None:
        return OpenAICompatibleProvider(
            base_url=settings.openrouter_base_url,
            api_key=settings.openrouter_api_key.get_secret_value(),
            model=settings.openrouter_model,
            embedding_model=settings.openrouter_embedding_model,
            dimensions=EMBEDDING_DIMENSIONS,
            timeout_seconds=settings.llm_timeout_seconds,
            name="openrouter",
            extra_headers={"HTTP-Referer": settings.public_url, "X-Title": "Annexa"},
        )
    if kind == "openai_compatible" and settings.openai_api_key is not None:
        return OpenAICompatibleProvider(
            base_url=settings.openai_base_url,
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.openai_model,
            embedding_model=settings.openai_embedding_model,
            dimensions=EMBEDDING_DIMENSIONS,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    return None


def _gemini(settings: Settings) -> GeminiProvider | None:
    if settings.gemini_api_key is None:
        return None
    return GeminiProvider(
        settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        embedding_model=settings.gemini_embedding_model,
        dimensions=EMBEDDING_DIMENSIONS,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def build_language_models(settings: Settings) -> LanguageModels:
    disabled = DisabledLLMProvider()
    llm: LLMProvider = disabled
    if settings.llm_provider == "gemini":
        llm = _gemini(settings) or disabled
    elif settings.llm_provider in ("openrouter", "openai_compatible"):
        llm = _openai_like(settings, settings.llm_provider) or disabled
    elif settings.llm_provider == "anthropic" and settings.anthropic_api_key is not None:
        llm = AnthropicProvider(
            api_key=settings.anthropic_api_key.get_secret_value(),
            model=settings.anthropic_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    embedding_kind = settings.resolved_embedding_provider
    embeddings: EmbeddingProvider = disabled
    if embedding_kind == "gemini":
        embeddings = _gemini(settings) or disabled
    elif embedding_kind in ("openrouter", "openai_compatible"):
        embeddings = _openai_like(settings, embedding_kind) or disabled
    if llm is not disabled:
        llm = InstrumentedLLM(llm)
    if embeddings is not disabled:
        embeddings = InstrumentedEmbeddings(embeddings, str(embedding_kind))
    return LanguageModels(llm=llm, embeddings=embeddings)


class TenantWebhookSecrets(WebhookSecrets):
    def __init__(self, container: "Container") -> None:
        self._container = container

    async def secret_for(self, tenant_id: TenantId) -> str | None:
        async with self._container.uow(tenant_id=tenant_id) as uow:
            encrypted = await uow.tenants.get_webhook_secret(tenant_id)
        if encrypted is None:
            return None
        return self._container.cipher.decrypt(encrypted)


def app_version() -> str:
    try:
        return version("annexa")
    except PackageNotFoundError:
        return "0"


def build_c2pa_signer(settings: Settings) -> ContentCredentialSigner | None:
    if not settings.c2pa_signing_cert or settings.c2pa_signing_key is None:
        return None
    return C2paSigner(
        certificate_chain=read_pem(settings.c2pa_signing_cert),
        private_key=read_pem(settings.c2pa_signing_key.get_secret_value()),
        algorithm=settings.c2pa_signing_alg,
        tsa_url=settings.c2pa_tsa_url,
        version=app_version(),
    )


class Container:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        clock: Clock | None = None,
        database: Database | None = None,
        models: LanguageModels | None = None,
        rate_limiter: RateLimiter | None = None,
        classifier: UseCaseClassifier | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.clock: Clock = clock or SystemClock()
        self.database = database or Database(
            self.settings.database_url, pool_size=self.settings.database_pool_size
        )
        self.redis: Redis = Redis.from_url(self.settings.redis_url)
        self.rate_limiter: RateLimiter = rate_limiter or RedisRateLimiter(self.redis)
        self.cipher = FernetSecretCipher(self.settings.encryption_key())
        self.slack_client = SlackClient()
        self.models = models or build_language_models(self.settings)
        self.rulepack: RulePack = load_rulepack(self.settings.rulepack_path)
        self.classifier: UseCaseClassifier = classifier or (
            LlmClassifier(self.models.llm)
            if self.settings.uses_llm_screening
            else KeywordClassifier()
        )
        self.token_settings = TokenSettings(
            secret=self.settings.jwt_key(),
            algorithm=self.settings.jwt_algorithm,
            issuer=self.settings.jwt_issuer,
            audience=self.settings.jwt_audience,
            expires_minutes=self.settings.jwt_access_expires_minutes,
        )
        self.auth = AuthService(
            lambda tenant: self.uow(tenant_id=tenant, bypass=tenant is None),
            self.clock,
            self.token_settings,
            self.cipher,
            public_url=self.settings.public_url,
            demo_email=self.settings.demo_login_email,
        )
        self.oidc = OidcService(
            lambda tenant: self.uow(tenant_id=tenant, bypass=tenant is None),
            HttpOidcClient(),
            self.cipher,
            self.clock,
            self.token_settings,
            redirect_uri=f"{self.settings.public_url.rstrip('/')}/auth/oidc/callback",
        )
        self.identity = IdentityAdminService(
            lambda tenant: self.uow(tenant_id=tenant, bypass=tenant is None),
            self.clock,
            self.cipher,
        )
        self.register = RegisterService(
            self.scoped,
            self.clock,
            self.classifier,
            self.rulepack.version,
            require_four_eyes=self.settings.require_four_eyes_approval,
        )
        self.signer = Ed25519Signer(
            self.settings.ledger_key(), self.settings.ledger_previous_public_keys
        )
        self.evidence = EvidenceLedgerService(
            self.scoped, self.clock, self.signer, lambda: self.uow(bypass=True)
        )
        self.compliance = ComplianceService(self.scoped, self.clock, self.rulepack)
        self.transparency = TransparencyService(self.scoped, self.clock)
        self.catalog = load_catalog(self.settings.catalog_path)
        self.suppliers = SupplierService(
            self.scoped,
            lambda tenant: self.uow(tenant_id=tenant, bypass=tenant is None),
            self.clock,
            self.catalog,
            self.register.create_system,
        )
        self.literacy = LiteracyService(
            self.scoped,
            lambda tenant: self.uow(tenant_id=tenant, bypass=tenant is None),
            self.clock,
        )
        self.marking = MarkingService(self.scoped, build_c2pa_signer(self.settings))
        self.monitoring = MonitoringService(self.scoped, lambda: self.uow(bypass=True), self.clock)
        self.trust = TrustService(
            self.scoped,
            lambda tenant: self.uow(tenant_id=tenant, bypass=tenant is None),
            self.clock,
            self.rulepack,
            self.models.llm if self.models.llm.name != "disabled" else None,
            four_eyes=self.settings.require_four_eyes_approval,
            tier_labels={t.value: label for t, label in TIER_LABELS.items()},
        )
        self.frameworks = FrameworkService(
            load_frameworks(self.settings.frameworks_path), self.trust.facts
        )
        self.documents = DocumentService(self.scoped, self.rulepack, self.clock)
        self.notification_targets = NotificationTargetService(self.scoped, self.clock, self.cipher)
        self.regulation = RegulationService(
            lambda: self.uow(bypass=True),
            self.models.embeddings,
            self.models.llm,
            version=self.settings.regulation_version,
            top_k=self.settings.rag_top_k,
        )
        self.regulation_watch = RegulationWatchService(
            lambda: self.uow(bypass=True),
            HttpPageFetcher(),
            load_watch_sources(self.settings.regulation_sources_path),
            self.clock,
            lambda event, payload: broadcast(
                lambda: self.uow(bypass=True), self.clock, event, payload
            ),
        )
        self.home = HomeService(
            uow_factory=self.scoped,
            clock=self.clock,
            rulepack=self.rulepack,
            register=self.register,
            compliance=self.compliance,
            transparency=self.transparency,
            suppliers=self.suppliers,
            literacy=self.literacy,
            monitoring=self.monitoring,
            evidence=self.evidence,
            regulation=self.regulation_watch,
            goal=self.settings.home_daily_goal,
        )
        self.drift = DriftService(
            lambda tenant: self.uow(tenant_id=tenant),
            TenantWebhookSecrets(self),
            GitHubPullRequestReporter(
                self.settings.github_token.get_secret_value()
                if self.settings.github_token
                else None,
                api_url=self.settings.github_api_url,
            ),
            self.clock,
        )
        smtp = (
            SmtpConfig(
                host=self.settings.smtp_host,
                port=self.settings.smtp_port,
                username=self.settings.smtp_username,
                password=self.settings.smtp_password.get_secret_value()
                if self.settings.smtp_password
                else None,
                sender=self.settings.smtp_from or "annexa@localhost",
                starttls=self.settings.smtp_starttls,
            )
            if self.settings.smtp_host
            else None
        )
        self.slack_approvals = SlackApprovalService(
            find_target=self._find_target,
            principal_for_email=self.auth.principal_for_email,
            register=self.register,
            slack=self.slack_client,
            cipher=self.cipher,
            clock=self.clock,
        )
        self.outbox_relay = OutboxRelayService(
            lambda: self.uow(bypass=True),
            ChannelRouter(
                HttpNotificationSender(),
                SmtpNotificationSender(smtp),
                TicketSender(self.cipher, self.settings.public_url),
                SlackAppSender(self.cipher, self.settings.public_url, self.slack_client),
            ),
            self.clock,
        )

    async def _find_target(self, target_id: NotificationTargetId) -> NotificationTarget | None:
        async with self.uow(bypass=True) as uow:
            return await uow.notification_targets.get(target_id)

    def uow(self, *, tenant_id: TenantId | None = None, bypass: bool = False) -> AppUnitOfWork:
        return AppUnitOfWork(
            self.database.session_factory,
            self.clock,
            tenant_id=tenant_id,
            bypass_tenant_isolation=bypass,
        )

    def scoped(self, principal: Principal) -> AppUnitOfWork:
        return self.uow(tenant_id=principal.tenant_id)

    async def aclose(self) -> None:
        await self.database.dispose()
        await self.redis.aclose()
