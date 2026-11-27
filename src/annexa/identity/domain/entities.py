from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from annexa.shared.domain.entity import BaseEntity
from annexa.shared.domain.ids import ApiKeyId, TenantId, UserId


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    COMPLIANCE_OFFICER = "compliance_officer"
    ENGINEER = "engineer"
    AUDITOR = "auditor"


class Permission(StrEnum):
    SYSTEMS_READ = "systems:read"
    SYSTEMS_WRITE = "systems:write"
    SYSTEMS_APPROVE = "systems:approve"
    EVIDENCE_READ = "evidence:read"
    EVIDENCE_WRITE = "evidence:write"
    DOCUMENTS_READ = "documents:read"
    REGULATION_ASK = "regulation:ask"
    USERS_MANAGE = "users:manage"
    API_KEYS_MANAGE = "api_keys:manage"
    INTEGRATIONS_MANAGE = "integrations:manage"
    AUDIT_READ = "audit:read"


class PrincipalKind(StrEnum):
    USER = "user"
    API_KEY = "api_key"


@dataclass(kw_only=True)
class Tenant(BaseEntity):
    id: TenantId
    name: str


@dataclass(kw_only=True)
class User(BaseEntity):
    id: UserId
    tenant_id: TenantId
    email: str
    role: Role
    is_active: bool = True
    mfa_enabled: bool = False


@dataclass(frozen=True, kw_only=True)
class ApiKey:
    id: ApiKeyId
    tenant_id: TenantId
    name: str
    prefix: str
    secret_hash: str
    scopes: frozenset[Permission]
    created_by: UserId
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None


@dataclass(frozen=True, kw_only=True)
class Principal:
    kind: PrincipalKind
    subject_id: str
    tenant_id: TenantId
    permissions: frozenset[Permission]
    role: Role | None = None
    user_id: UserId | None = None

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions


class AuthTokenKind(StrEnum):
    REFRESH = "refresh"
    PASSWORD_RESET = "password_reset"


@dataclass(frozen=True, kw_only=True)
class AuthToken:
    id: str
    tenant_id: TenantId
    user_id: UserId
    kind: AuthTokenKind
    family_id: str
    expires_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class MfaState:
    secret_encrypted: str | None
    enabled: bool
    last_step: int | None
    recovery_code_hashes: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class OidcConfig:
    tenant_id: TenantId
    issuer: str
    client_id: str
    client_secret_encrypted: str
    allowed_domains: tuple[str, ...]
    default_role: Role
    enabled: bool = True
