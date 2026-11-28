import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from annexa.compliance.domain.media import inspect_media
from annexa.compliance.domain.notices import NoticeLanguage, build_notices
from annexa.compliance.domain.transparency import (
    ContentType,
    FindingStatus,
    MarkingMethod,
    TransparencyProfile,
    assess_article_50,
    check_disclosure,
)
from annexa.shared.domain.exceptions import InvalidInputError
from annexa.shared.domain.ids import SystemId, TenantId


def profile(**values: Any) -> TransparencyProfile:
    return TransparencyProfile(
        tenant_id=TenantId(uuid.uuid4()), system_id=SystemId(uuid.uuid4()), **values
    )


def statuses(p: TransparencyProfile) -> dict[str, FindingStatus]:
    return {f.paragraph: f.status for f in assess_article_50(p)}


def test_a_system_with_no_answers_has_no_duties() -> None:
    assert set(statuses(profile()).values()) == {FindingStatus.NOT_APPLICABLE}


def test_chatbot_without_disclosure_has_gaps() -> None:
    result = statuses(profile(interacts_with_people=True))
    assert result["Article 50(1)"] == FindingStatus.GAP
    assert result["Article 50(5)"] == FindingStatus.GAP


def test_chatbot_with_clear_disclosure_meets_article_50_1() -> None:
    result = statuses(
        profile(
            interacts_with_people=True,
            disclosed_at_first_interaction=True,
            disclosure_text="Hi, I'm Ava, an AI assistant for NordHR.",
            accessible_format=True,
        )
    )
    assert result["Article 50(1)"] == FindingStatus.MET
    assert result["Article 50(5)"] == FindingStatus.MET


def test_vague_disclosure_wording_is_still_a_gap() -> None:
    finding = assess_article_50(
        profile(
            interacts_with_people=True,
            disclosed_at_first_interaction=True,
            disclosure_text="Hi, I'm Ava from NordHR. How can I help?",
        )
    )[0]
    assert finding.status == FindingStatus.GAP
    assert any("Rewrite" in a for a in finding.actions)


def test_obvious_interaction_needs_a_rationale() -> None:
    with pytest.raises(InvalidInputError):
        profile(interacts_with_people=True, interaction_obvious=True, obvious_rationale="obvious")
    exempt = profile(
        interacts_with_people=True,
        interaction_obvious=True,
        obvious_rationale="Users open a product literally called AI Translator.",
    )
    assert statuses(exempt)["Article 50(1)"] == FindingStatus.EXEMPT


def test_synthetic_content_needs_types_and_a_machine_readable_marking() -> None:
    with pytest.raises(InvalidInputError):
        profile(generates_synthetic_content=True)
    unmarked = profile(
        generates_synthetic_content=True, content_types=frozenset({ContentType.IMAGE})
    )
    assert statuses(unmarked)["Article 50(2)"] == FindingStatus.GAP
    marked = profile(
        generates_synthetic_content=True,
        content_types=frozenset({ContentType.IMAGE}),
        marking_method=MarkingMethod.C2PA,
    )
    assert statuses(marked)["Article 50(2)"] == FindingStatus.MET
    editing = profile(
        generates_synthetic_content=True,
        content_types=frozenset({ContentType.TEXT}),
        assistive_editing_only=True,
    )
    assert statuses(editing)["Article 50(2)"] == FindingStatus.EXEMPT


def test_deployer_duties() -> None:
    result = statuses(
        profile(
            emotion_or_biometric=True,
            deepfakes=True,
            deepfakes_labelled=True,
            public_interest_text=True,
            editorial_review=True,
        )
    )
    assert result["Article 50(3)"] == FindingStatus.GAP
    assert result["Article 50(4), deepfakes"] == FindingStatus.MET
    assert result["Article 50(4), public-interest text"] == FindingStatus.EXEMPT


def test_revise_bumps_version() -> None:
    now = datetime(2026, 11, 1, tzinfo=UTC)
    revised = profile().revise(by=None, at=now, interacts_with_people=True)
    assert revised.version == 1
    assert revised.updated_at == now
    assert revised.interacts_with_people


@pytest.mark.parametrize(
    "text",
    [
        "Hi, I'm an AI assistant. Ask me anything.",
        "You are chatting with a virtual assistant.",
        "Bonjour, je suis un assistant virtuel de NordHR.",
        "Hallo, ich bin ein KI-Assistent.",
        "Hola, soy un asistente virtual.",
    ],
)
def test_clear_disclosures_pass(text: str) -> None:
    assert check_disclosure(text).passes


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "empty"),
        ("Bonjour, j'ai une question pour vous.", "Nothing in the text"),
        ("Hi, I'm Sam. I am a real person, not an AI.", "claims the speaker is human"),
        ("Welcome to NordHR. " * 20 + "I am an AI assistant.", "comes late"),
    ],
)
def test_weak_disclosures_fail(text: str, problem: str) -> None:
    result = check_disclosure(text)
    assert not result.passes
    assert any(problem in p for p in result.problems)


def test_disclosure_check_rejects_long_text() -> None:
    with pytest.raises(InvalidInputError):
        check_disclosure("a" * 2001)


def test_notices_follow_the_answers() -> None:
    chatbot = profile(interacts_with_people=True)
    keys = [
        n.key
        for n in build_notices(
            chatbot, system_name="Ava", org_name="NordHR", language=NoticeLanguage.EN
        )
    ]
    assert keys == ["chat_first_message", "chat_label", "voice_greeting"]
    french = build_notices(
        chatbot, system_name="Ava", org_name="NordHR", language=NoticeLanguage.FR
    )
    assert "Ava" in french[0].text and "NordHR" in french[0].text
    assert all(check_disclosure(n.text).passes for n in french if n.key != "chat_label")
    assert (
        build_notices(profile(), system_name="Ava", org_name="NordHR", language=NoticeLanguage.DE)
        == []
    )


def test_every_language_produces_valid_disclosures() -> None:
    everything = profile(
        interacts_with_people=True,
        generates_synthetic_content=True,
        content_types=frozenset({ContentType.VIDEO}),
        emotion_or_biometric=True,
        deepfakes=True,
        public_interest_text=True,
    )
    for language in NoticeLanguage:
        notices = build_notices(everything, system_name="Ava", org_name="NordHR", language=language)
        assert len(notices) == 7
        first = next(n for n in notices if n.key == "chat_first_message")
        assert check_disclosure(first.text).passes, language


def test_media_without_marking() -> None:
    result = inspect_media(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    assert result.format == "png"
    assert not result.machine_readable_marking
    assert "watermark" in result.note


def test_media_with_c2pa_and_iptc_source_type() -> None:
    data = (
        b"\xff\xd8\xff\xe0"
        + b"jumb....c2pa.manifest"
        + b"http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
    )
    result = inspect_media(data)
    assert result.format == "jpeg"
    assert result.c2pa_manifest
    assert result.ai_source_type == "trainedAlgorithmicMedia"
    assert result.machine_readable_marking


def test_media_format_sniffing() -> None:
    assert inspect_media(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 8).format == "iso-media"
    assert inspect_media(b"RIFF\x00\x00\x00\x00WAVE").format == "wav"
    assert inspect_media(b"hello").format == "unknown"


@pytest.mark.parametrize(
    "text",
    [
        "Je suis un assistant d'intelligence artificielle.",
        "Cet assistant repose sur l'IA.",
        "Ich bin ein KI-gestützter Assistent.",
    ],
)
def test_terms_after_an_apostrophe_still_count(text: str) -> None:
    assert check_disclosure(text).passes
