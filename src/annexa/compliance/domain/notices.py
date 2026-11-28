from dataclasses import dataclass
from enum import StrEnum

from annexa.compliance.domain.transparency import ContentType, TransparencyProfile


class NoticeLanguage(StrEnum):
    EN = "en"
    FR = "fr"
    DE = "de"
    ES = "es"


@dataclass(frozen=True, kw_only=True)
class Notice:
    key: str
    paragraph: str
    where: str
    text: str


TEMPLATES: dict[NoticeLanguage, dict[str, str]] = {
    NoticeLanguage.EN: {
        "chat_first_message": (
            "Hi, I'm {system}, an AI assistant for {org}. I'm not a person, "
            "and I can make mistakes. Ask for a human at any time."
        ),
        "chat_label": "AI assistant",
        "voice_greeting": (
            "You're speaking with an automated AI assistant from {org}. "
            'Say "agent" at any time to reach a person.'
        ),
        "synthetic_label": "Created with AI by {org}.",
        "deepfake_label": "This {media} was generated or altered with AI.",
        "public_text_note": "This text was generated with AI and published by {org}.",
        "emotion_notice": (
            "{org} uses an AI system here that analyses {what}. "
            "Ask staff for details or for an alternative."
        ),
    },
    NoticeLanguage.FR: {
        "chat_first_message": (
            "Bonjour, je suis {system}, un assistant d'intelligence artificielle de {org}. "
            "Je ne suis pas une personne et je peux me tromper. "
            "Demandez un conseiller humain à tout moment."
        ),
        "chat_label": "Assistant IA",
        "voice_greeting": (
            "Vous parlez avec un assistant automatique d'intelligence artificielle de {org}. "
            "Dites « conseiller » à tout moment pour joindre une personne."
        ),
        "synthetic_label": "Créé avec l'IA par {org}.",
        "deepfake_label": "Ce contenu a été généré ou modifié par l'IA.",
        "public_text_note": "Ce texte a été généré par l'IA et publié par {org}.",
        "emotion_notice": (
            "{org} utilise ici un système d'IA qui analyse {what}. "
            "Demandez au personnel plus d'informations ou une alternative."
        ),
    },
    NoticeLanguage.DE: {
        "chat_first_message": (
            "Hallo, ich bin {system}, ein KI-Assistent von {org}. Ich bin kein Mensch "
            "und kann Fehler machen. Sie können jederzeit nach einem Mitarbeiter fragen."
        ),
        "chat_label": "KI-Assistent",
        "voice_greeting": (
            "Sie sprechen mit einem automatischen KI-Assistenten von {org}. "
            "Sagen Sie jederzeit „Mitarbeiter“, um mit einem Menschen zu sprechen."
        ),
        "synthetic_label": "Mit KI erstellt von {org}.",
        "deepfake_label": "Dieser Inhalt wurde mit KI erzeugt oder verändert.",
        "public_text_note": "Dieser Text wurde mit KI erstellt und von {org} veröffentlicht.",
        "emotion_notice": (
            "{org} setzt hier ein KI-System ein, das {what} analysiert. "
            "Fragen Sie unser Personal nach Details oder einer Alternative."
        ),
    },
    NoticeLanguage.ES: {
        "chat_first_message": (
            "Hola, soy {system}, un asistente de inteligencia artificial de {org}. "
            "No soy una persona y puedo cometer errores. "
            "Puede pedir hablar con una persona en cualquier momento."
        ),
        "chat_label": "Asistente de IA",
        "voice_greeting": (
            "Está hablando con un asistente automático de inteligencia artificial de {org}. "
            "Diga «agente» en cualquier momento para hablar con una persona."
        ),
        "synthetic_label": "Creado con IA por {org}.",
        "deepfake_label": "Este contenido ha sido generado o modificado con IA.",
        "public_text_note": "Este texto ha sido generado con IA y publicado por {org}.",
        "emotion_notice": (
            "{org} utiliza aquí un sistema de IA que analiza {what}. "
            "Pida al personal más información o una alternativa."
        ),
    },
}

WHAT: dict[NoticeLanguage, str] = {
    NoticeLanguage.EN: "facial expressions or other biometric signals",
    NoticeLanguage.FR: "les expressions du visage ou d'autres signaux biométriques",
    NoticeLanguage.DE: "Gesichtsausdrücke oder andere biometrische Merkmale",
    NoticeLanguage.ES: "expresiones faciales u otras señales biométricas",
}

MEDIA: dict[ContentType, str] = {
    ContentType.IMAGE: "image",
    ContentType.AUDIO: "audio",
    ContentType.VIDEO: "video",
    ContentType.TEXT: "content",
}


def build_notices(
    profile: TransparencyProfile, *, system_name: str, org_name: str, language: NoticeLanguage
) -> list[Notice]:
    words = TEMPLATES[language]
    values = {"system": system_name, "org": org_name, "what": WHAT[language]}

    def make(key: str, paragraph: str, where: str, **extra: str) -> Notice:
        return Notice(
            key=key, paragraph=paragraph, where=where, text=words[key].format(**values, **extra)
        )

    notices: list[Notice] = []
    if profile.interacts_with_people and not profile.interaction_obvious:
        notices.append(make("chat_first_message", "Article 50(1)", "First message in a chat"))
        notices.append(make("chat_label", "Article 50(1)", "Label next to the assistant's name"))
        notices.append(make("voice_greeting", "Article 50(1)", "Start of a call or voice session"))
    if profile.generates_synthetic_content and not profile.assistive_editing_only:
        notices.append(
            make("synthetic_label", "Article 50(2)", "Visible label beside generated content")
        )
    if profile.deepfakes:
        media = next(
            (
                MEDIA[c]
                for c in (ContentType.VIDEO, ContentType.IMAGE, ContentType.AUDIO)
                if c in profile.content_types
            ),
            "content",
        )
        notices.append(
            make("deepfake_label", "Article 50(4)", "On or next to the content", media=media)
        )
    if profile.public_interest_text and not profile.editorial_review:
        notices.append(
            make("public_text_note", "Article 50(4)", "At the top or bottom of the article")
        )
    if profile.emotion_or_biometric:
        notices.append(
            make("emotion_notice", "Article 50(3)", "Sign or screen before people are exposed")
        )
    return notices
