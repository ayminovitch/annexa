import hashlib
import hmac
import json
from typing import Any

APPROVE = "annexa_approve"
REJECT = "annexa_reject"
DECISION_VIEW = "annexa_decision"
NOTE_BLOCK = "note"
NOTE_INPUT = "note_input"
MAX_AGE_SECONDS = 300


def verify_signature(
    signing_secret: str, timestamp: str, body: bytes, signature: str, now: float
) -> bool:
    try:
        sent = int(timestamp)
    except ValueError:
        return False
    if abs(now - sent) > MAX_AGE_SECONDS:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _text(value: str) -> dict[str, Any]:
    return {"type": "mrkdwn", "text": value}


def _escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def message_blocks(summary: str, payload: dict[str, Any], link: str | None) -> list[dict[str, Any]]:
    lines = summary.splitlines()
    heading = _escape(lines[0]) if lines else ""
    details = "\n".join(_escape(line) for line in lines[1:])
    if link:
        heading = f"<{link}|{heading}>"
    blocks: list[dict[str, Any]] = [{"type": "section", "text": _text(f"*{heading}*")}]
    if details:
        blocks.append({"type": "section", "text": _text(details)})
    assessment_id = payload.get("assessment_id")
    system_id = payload.get("system_id")
    if assessment_id and system_id and "proposed_tier" in payload:
        value = json.dumps({"assessment_id": assessment_id, "system_id": system_id})
        blocks.append(
            {
                "type": "actions",
                "block_id": "annexa_review",
                "elements": [
                    {
                        "type": "button",
                        "action_id": APPROVE,
                        "style": "primary",
                        "text": {"type": "plain_text", "text": "Approve as proposed"},
                        "value": value,
                    },
                    {
                        "type": "button",
                        "action_id": REJECT,
                        "style": "danger",
                        "text": {"type": "plain_text", "text": "Send back"},
                        "value": value,
                    },
                ],
            }
        )
    return blocks


def decision_view(
    *, approve: bool, system_name: str, proposed_tier: str, metadata: dict[str, Any]
) -> dict[str, Any]:
    verb = "Approve" if approve else "Send back"
    intro = (
        f"Approve *{_escape(system_name)}* as *{_escape(proposed_tier)}*. "
        "To change the tier or role, review it in Annexa instead."
        if approve
        else f"Send *{_escape(system_name)}* back for another screening."
    )
    return {
        "type": "modal",
        "callback_id": DECISION_VIEW,
        "private_metadata": json.dumps(metadata),
        "title": {"type": "plain_text", "text": f"{verb} classification"[:24]},
        "submit": {"type": "plain_text", "text": verb},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {"type": "section", "text": _text(intro)},
            {
                "type": "input",
                "block_id": NOTE_BLOCK,
                "label": {"type": "plain_text", "text": "Reason for the decision"},
                "hint": {
                    "type": "plain_text",
                    "text": "Recorded with your name in Annexa's audit trail.",
                },
                "element": {
                    "type": "plain_text_input",
                    "action_id": NOTE_INPUT,
                    "multiline": True,
                    "max_length": 4000,
                },
            },
        ],
    }


def decided_blocks(
    original: list[dict[str, Any]], *, approve: bool, reviewer: str, note: str
) -> list[dict[str, Any]]:
    kept = [b for b in original if b.get("type") != "actions"]
    verdict = "Approved" if approve else "Sent back"
    kept.append(
        {
            "type": "context",
            "elements": [_text(f"{verdict} by {_escape(reviewer)}: {_escape(note)}"[:2900])],
        }
    )
    return kept
