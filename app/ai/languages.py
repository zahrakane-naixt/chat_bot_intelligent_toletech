"""Langues gérées par le chatbot : français, anglais, wolof."""
from typing import Literal

Language = Literal["fr", "en", "wo"]
DEFAULT_LANGUAGE: Language = "fr"

LANGUAGES: dict[str, dict[str, str]] = {
    "fr": {
        "name": "français",
        "live_code": "fr-FR",
        "directive": "Réponds UNIQUEMENT en français, même si la question est posée dans une autre langue.",
    },
    "en": {
        "name": "English",
        "live_code": "en-US",
        "directive": "Answer ONLY in English, even if the question is asked in another language.",
    },
    "wo": {
        "name": "wolof",
        "live_code": "wo",
        "directive": (
            "L'utilisateur parle wolof. Réponds UNIQUEMENT en wolof (alphabet latin), "
            "même si la question est posée dans une autre langue. Garde les chiffres, "
            "noms propres et noms de chambres froides tels quels."
        ),
    },
}


def language_directive(language: str) -> str:
    """Consigne à ajouter au system prompt pour imposer la langue de réponse."""
    return "\n\nLANGUE DE RÉPONSE : " + LANGUAGES[language]["directive"]


def live_language_code(language: str) -> str:
    """Code de langue (BCP-47) passé à la voix de l'API Live."""
    return LANGUAGES[language]["live_code"]
