import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import parse_qs

import httpx
import structlog

from annexa.assessment.application.services import RegisterService
from annexa.assessment.domain.entities import AssessmentStatus
from annexa.identity.domain.entities import Permission, Principal
from annexa.notifications.domain.outbox import NotificationChannel, NotificationTarget
from annexa.notifications.domain.slack import (
    APPROVE,
    DECISION_VIEW,
    NOTE_BLOCK,
    NOTE_INPUT,
    REJECT,
    decided_blocks,
    decision_view,
    verify_signature,
)
from annexa.shared.application.secrets import SecretCipher
from annexa.shared.domain.exceptions import DomainError
from annexa.shared.domain.ids import AssessmentId, NotificationTargetId, SystemId, TenantId
from annexa.shared.domain.time import Clock

logger = structlog.get_logger()

METADATA_LIMIT = 2900


class SlackPort(Protocol):
    async def call(self, token: str, method: str, body: dict[str, Any]) -> dict[str, Any]: ...

    async def user_email(self, token: str, user_id: str) -> str | None: ...

    async def respond(self, response_url: str, body: dict[str, Any]) -> None: ...


@dataclass(frozen=True, kw_only=True)
class SlackReply:
    status: int
    body: dict[str, Any] | None = None


class SlackApprovalService:
    def __init__(
        self,
        *,
        find_target: Callable[[NotificationTargetId], Awaitable[NotificationTarget | None]],
        principal_for_email: Callable[[TenantId, str], Awaitable[Principal | None]],
        register: RegisterService,
        slack: SlackPort,
        cipher: SecretCipher,
        clock: Clock,
    ) -> None:
        self._find_target = find_target
        self._principal_for_email = principal_for_email
        self._register = register
        self._slack = slack
        self._cipher = cipher
        self._clock = clock

    async def handle(
        self, target_id: NotificationTargetId, *, timestamp: str, signature: str, body: bytes
    ) -> SlackReply:
        target = await self._find_target(target_id)
        if target is None or target.channel != NotificationChannel.SLACK_APP or not target.active:
            return SlackReply(status=404)
        secrets = self._secrets(target)
        if secrets is None or not verify_signature(
            secrets["signing_secret"], timestamp, body, signature, self._clock.now().timestamp()
        ):
            return SlackReply(status=401)
        try:
            payload = json.loads(parse_qs(body.decode("utf-8")).get("payload", ["{}"])[0])
        except (ValueError, UnicodeDecodeError):
            return SlackReply(status=400)
        kind = payload.get("type")
        token = secrets["bot_token"]
        if kind == "block_actions":
            await self._open_decision(target, token, payload)
            return SlackReply(status=200)
        if kind == "view_submission" and (payload.get("view") or {}).get("callback_id") == (
            DECISION_VIEW
        ):
            return await self._submit(target, token, payload)
        return SlackReply(status=200)

    def _secrets(self, target: NotificationTarget) -> dict[str, str] | None:
        if not target.credentials:
            return None
        try:
            data = json.loads(self._cipher.decrypt(target.credentials))
        except ValueError:
            return None
        if not {"bot_token", "signing_secret"} <= data.keys():
            return None
        return {str(k): str(v) for k, v in data.items()}

    async def _reviewer(
        self, target: NotificationTarget, token: str, user_id: str
    ) -> Principal | None:
        email = await self._slack.user_email(token, user_id)
        if email is None:
            return None
        principal = await self._principal_for_email(target.tenant_id, email)
        if principal is None or not principal.can(Permission.SYSTEMS_APPROVE):
            return None
        return principal

    async def _open_decision(
        self, target: NotificationTarget, token: str, payload: dict[str, Any]
    ) -> None:
        action: dict[str, Any] = next(iter(payload.get("actions") or []), {})
        action_id = action.get("action_id")
        if action_id not in (APPROVE, REJECT):
            return
        response_url = str(payload.get("response_url") or "")
        user_id = str((payload.get("user") or {}).get("id") or "")
        reviewer = await self._reviewer(target, token, user_id)
        if reviewer is None:
            await self._slack.respond(
                response_url,
                {
                    "response_type": "ephemeral",
                    "replace_original": False,
                    "text": (
                        "Only Annexa members who can approve classifications can decide here. "
                        "Your Slack e-mail address must match your Annexa account."
                    ),
                },
            )
            return
        try:
            ids = json.loads(action.get("value") or "{}")
            system_id = SystemId(ids["system_id"])
            assessment_id = ids["assessment_id"]
            system = await self._register.get_system(reviewer, system_id)
            assessment = next(
                a
                for a in await self._register.list_assessments(reviewer, system_id)
                if str(a.id) == assessment_id
            )
        except (KeyError, ValueError, StopIteration, DomainError):
            await self._slack.respond(
                response_url,
                {"response_type": "ephemeral", "replace_original": False, "text": "Not found."},
            )
            return
        if assessment.status != AssessmentStatus.PENDING_REVIEW:
            await self._slack.respond(
                response_url,
                {
                    "response_type": "ephemeral",
                    "replace_original": False,
                    "text": "This assessment has already been decided.",
                },
            )
            return
        original = payload.get("message") or {}
        metadata: dict[str, Any] = {
            "system_id": str(system_id),
            "assessment_id": assessment_id,
            "approve": action_id == APPROVE,
            "response_url": response_url,
            "text": str(original.get("text") or "")[:500],
            "blocks": [b for b in original.get("blocks") or [] if b.get("type") != "actions"],
        }
        if len(json.dumps(metadata)) > METADATA_LIMIT:
            metadata["blocks"] = []
        view = decision_view(
            approve=action_id == APPROVE,
            system_name=system.name,
            proposed_tier=assessment.screening.risk_tier.value,
            metadata=metadata,
        )
        await self._slack.call(
            token, "views.open", {"trigger_id": payload.get("trigger_id"), "view": view}
        )

    async def _submit(
        self, target: NotificationTarget, token: str, payload: dict[str, Any]
    ) -> SlackReply:
        view = payload.get("view") or {}
        user = payload.get("user") or {}
        try:
            meta = json.loads(view.get("private_metadata") or "{}")
            note = str(view["state"]["values"][NOTE_BLOCK][NOTE_INPUT].get("value") or "").strip()
        except (KeyError, TypeError, ValueError):
            return SlackReply(status=400)

        def error(text: str) -> SlackReply:
            return SlackReply(
                status=200, body={"response_action": "errors", "errors": {NOTE_BLOCK: text}}
            )

        reviewer = await self._reviewer(target, token, str(user.get("id") or ""))
        if reviewer is None:
            return error("You can't approve classifications in Annexa.")
        if not note:
            return error("Explain the decision.")
        approve = bool(meta.get("approve"))
        try:
            await self._register.decide_assessment(
                reviewer,
                SystemId(meta["system_id"]),
                AssessmentId(meta["assessment_id"]),
                approve=approve,
                note=note,
            )
        except DomainError as exc:
            return error(exc.detail)
        except (KeyError, ValueError):
            return SlackReply(status=400)
        response_url = str(meta.get("response_url") or "")
        if response_url and meta.get("blocks"):
            try:
                await self._slack.respond(
                    response_url,
                    {
                        "replace_original": True,
                        "text": meta.get("text") or "Decision recorded in Annexa.",
                        "blocks": decided_blocks(
                            meta["blocks"],
                            approve=approve,
                            reviewer=str(user.get("name") or user.get("username") or "a reviewer"),
                            note=note,
                        ),
                    },
                )
            except httpx.HTTPError as exc:
                logger.warning("slack_message_update_failed", error=str(exc))
        return SlackReply(status=200)
