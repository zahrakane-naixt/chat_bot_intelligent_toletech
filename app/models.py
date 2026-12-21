from typing import Optional

from pydantic import BaseModel, Field

from app.ai.languages import DEFAULT_LANGUAGE, Language


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: Optional[str] = None  # absent = nouvelle conversation
    language: Language = Field(
        default=DEFAULT_LANGUAGE,
        description="Langue de l'utilisateur ET de la réponse : fr, en ou wo (wolof).",
    )


class ChatResponse(BaseModel):
    response: str
    session_id: Optional[str] = None
    tools_used: Optional[list[dict]] = None


class VoiceChatResponse(ChatResponse):
    """Réponse à un message vocal : texte + audio (WAV en base64)."""

    audio_base64: str  # WAV de la réponse, encodé en base64
    audio_mime: str = "audio/wav"
    transcript: Optional[str] = None  # ce que l'utilisateur a dit, tel que compris
