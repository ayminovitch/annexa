from annexa.identity.domain.entities import Permission, Principal, Role
from annexa.shared.domain.actor import Actor
from annexa.shared.domain.exceptions import PermissionDeniedError

_P = Permission

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(Permission) - {_P.SYSTEMS_APPROVE},
    Role.COMPLIANCE_OFFICER: frozenset(
        {
            _P.SYSTEMS_READ,
            _P.SYSTEMS_WRITE,
            _P.SYSTEMS_APPROVE,
            _P.AUDIT_READ,
            _P.EVIDENCE_READ,
            _P.DOCUMENTS_READ,
            _P.REGULATION_ASK,
        }
    ),
    Role.ENGINEER: frozenset(
        {
            _P.SYSTEMS_READ,
            _P.SYSTEMS_WRITE,
            _P.EVIDENCE_READ,
            _P.EVIDENCE_WRITE,
            _P.DOCUMENTS_READ,
            _P.REGULATION_ASK,
        }
    ),
    Role.AUDITOR: frozenset({_P.SYSTEMS_READ, _P.EVIDENCE_READ, _P.DOCUMENTS_READ, _P.AUDIT_READ}),
}

API_KEY_ALLOWED_SCOPES: frozenset[Permission] = frozenset(
    {_P.SYSTEMS_READ, _P.EVIDENCE_READ, _P.EVIDENCE_WRITE, _P.DOCUMENTS_READ}
)


DEMO_FORBIDDEN: frozenset[Permission] = frozenset(
    {_P.USERS_MANAGE, _P.API_KEYS_MANAGE, _P.INTEGRATIONS_MANAGE}
)


def can_be_shared_demo(role: Role) -> bool:
    return not (ROLE_PERMISSIONS[role] & DEMO_FORBIDDEN)


def permissions_for(role: Role) -> frozenset[Permission]:
    return ROLE_PERMISSIONS[role]


def require(principal: Principal, permission: Permission) -> None:
    if not principal.can(permission):
        raise PermissionDeniedError(f"This action requires the '{permission.value}' permission.")


def can_assign_role(actor_role: Role, target_role: Role) -> bool:
    if actor_role == Role.OWNER:
        return True
    if actor_role == Role.ADMIN:
        return target_role != Role.OWNER
    return False


def actor_of(principal: Principal) -> Actor:
    return Actor(kind=principal.kind.value, id=principal.subject_id)
