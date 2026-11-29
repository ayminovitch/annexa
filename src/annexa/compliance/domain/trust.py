import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import TenantId, UserId

_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,46}[a-z0-9])$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
RESERVED_SLUGS = frozenset(
    {"admin", "answers", "api", "console", "static", "trust", "annexa", "www", "help"}
)
MAX_SUMMARY = 600
MAX_INTRO = 2000


def suggest_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48].strip("-")
    return slug if len(slug) >= 3 else f"{slug or 'org'}-ai"


@dataclass(frozen=True, kw_only=True)
class TrustPage:
    tenant_id: TenantId
    slug: str = ""
    enabled: bool = False
    headline: str = ""
    intro: str = ""
    contact_email: str | None = None
    systems: dict[str, str] = field(default_factory=dict)
    version: int = 0
    updated_by: UserId | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.version == 0:
            return
        if not _SLUG.match(self.slug) or self.slug in RESERVED_SLUGS:
            raise InvalidInputError(
                "Use 3 to 48 lowercase letters, numbers and hyphens for the page address."
            )
        if len(self.headline) > 200:
            raise InvalidInputError("Keep the headline under 200 characters.")
        if len(self.intro) > MAX_INTRO:
            raise InvalidInputError(f"Keep the introduction under {MAX_INTRO} characters.")
        if self.contact_email is not None and not _EMAIL.match(self.contact_email):
            raise InvalidInputError("Enter a valid contact e-mail address.")
        if any(len(s) > MAX_SUMMARY for s in self.systems.values()):
            raise InvalidInputError(f"Keep each public summary under {MAX_SUMMARY} characters.")
        if len(self.systems) > 200:
            raise InvalidInputError("Publish at most 200 systems.")

    def revise(self, *, by: UserId | None, at: datetime, **changes: Any) -> "TrustPage":
        if "slug" in changes:
            changes["slug"] = (changes["slug"] or "").strip().lower()
        if "contact_email" in changes:
            email = (changes["contact_email"] or "").strip().lower()
            changes["contact_email"] = email or None
        for name in ("headline", "intro"):
            if name in changes:
                changes[name] = (changes[name] or "").strip()
        if "systems" in changes:
            changes["systems"] = {
                str(k): (v or "").strip() for k, v in dict(changes["systems"]).items()
            }
        return replace(self, **changes, version=self.version + 1, updated_by=by, updated_at=at)
