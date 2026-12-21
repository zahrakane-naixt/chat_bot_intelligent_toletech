import base64
import time
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pymongo.database import Database

from app.ai.engine import (
    ask_ai,
    PROPRIETAIRE_SYSTEM_PROMPT,
    AGENT_SYSTEM_PROMPT,
    ADMIN_SYSTEM_PROMPT,
    AGRICULTEUR_SYSTEM_PROMPT,
)
from app.ai.tools import (
    PROPRIETAIRE_TOOLS,
    AGENT_TOOLS,
    ADMIN_TOOLS,
    AGRICULTEUR_TOOLS,
)
from app.ai.audio import AudioError, to_pcm
from app.ai.languages import DEFAULT_LANGUAGE, Language
from app.ai.voice_engine import ask_ai_voice
from app.config import settings
from app.database import get_db
from app.logging_config import clip, get_logger
from app.models import ChatRequest, ChatResponse, VoiceChatResponse
from app.security import rate_limit
from app.services import session_service
from app.services.user_service import get_user, has_role

router = APIRouter(prefix="/chat", tags=["chat"])
logger = get_logger("chat")


RETRY_AFTER_SECONDS = "30"


def _service_unavailable(message: str) -> HTTPException:
    """503 + Retry-After : le client sait que c'est temporaire et peut réessayer."""
    return HTTPException(
        status_code=503, detail=message, headers={"Retry-After": RETRY_AFTER_SECONDS}
    )


NO_ROLE_MESSAGE = (
    "Ce chatbot ne répond actuellement qu'aux questions des "
    "propriétaires, des agents, des administrateurs et des "
    "agriculteurs. Votre compte n'a pas l'un de ces rôles."
)


def _load_user(db: Database, user_id: str) -> dict:
    user = get_user(db, user_id)
    if user is None:
        # Compte supprimé alors que le token est encore valide.
        raise HTTPException(
            status_code=401,
            detail="Authentification invalide.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _role_setup(user: dict) -> Optional[tuple[list[dict], str]]:
    """(outils, system prompt) du rôle de l'utilisateur, ou None s'il n'en a pas."""
    for role, tools, prompt in (
        ("ADMIN", ADMIN_TOOLS, ADMIN_SYSTEM_PROMPT),
        ("PROPRIETAIRE", PROPRIETAIRE_TOOLS, PROPRIETAIRE_SYSTEM_PROMPT),
        ("AGENT", AGENT_TOOLS, AGENT_SYSTEM_PROMPT),
        ("AGRICULTEUR", AGRICULTEUR_TOOLS, AGRICULTEUR_SYSTEM_PROMPT),
    ):
        if has_role(user, role):
            logger.info("rôle retenu : %s (%d outils)", role, len(tools))
            return tools, prompt
    logger.warning("utilisateur %s sans rôle géré (roles=%s)", user.get("_id"), user.get("roles"))
    return None


def _open_session(
    db: Database, user_id: str, session_id: Optional[str]
) -> tuple[list[dict], str]:
    # Une session absente ou appartenant à un autre utilisateur est ignorée :
    # on repart d'une nouvelle session (évite aussi un upsert en conflit).
    history: list[dict] = []
    if session_id:
        history = session_service.load_history(db, session_id, user_id)
    if not history:
        if session_id:
            logger.info("session %s inconnue, expirée ou d'un autre utilisateur : nouvelle session", session_id)
        session_id = session_service.new_session_id()
        logger.info("nouvelle session %s", session_id)
    else:
        logger.info("session %s reprise (%d messages d'historique)", session_id, len(history))
    return history, session_id


@router.post("", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    user_id: str = Depends(rate_limit),  # id issu du JWT, jamais du corps
    db: Database = Depends(get_db),
):
    started = time.perf_counter()
    logger.info("TEXTE reçu de user=%s langue=%s : %s", user_id, request.language, clip(request.message))
    user = _load_user(db, user_id)
    setup = _role_setup(user)
    if setup is None:
        return ChatResponse(response=NO_ROLE_MESSAGE, tools_used=None)
    tools, system_prompt = setup

    history, session_id = _open_session(db, user_id, request.session_id)

    result = ask_ai(
        db, user_id, request.message, tools, system_prompt, history, request.language
    )
    if result.pop("unavailable", False):
        logger.error("TEXTE : Gemini indisponible -> réponse HTTP 503")
        raise _service_unavailable(result["response"])
    logger.info(
        "TEXTE terminé en %.1fs : ok=%s outils=%s",
        time.perf_counter() - started,
        result.get("ok"),
        [t["name"] for t in result["tools_used"]],
    )

    # On ne mémorise que les échanges réussis (texte uniquement).
    if result.pop("ok", False):
        history = history + [
            {"role": "user", "content": request.message},
            {"role": "assistant", "content": result["response"]},
        ]
        session_service.save_history(db, session_id, user_id, history)
        logger.info("session %s enregistrée (%d messages)", session_id, len(history))
    else:
        logger.warning("échange non enregistré (échec côté IA) : session %s", session_id)

    return ChatResponse(session_id=session_id, **result)


@router.post("/voice", response_model=VoiceChatResponse)
async def chat_voice(
    request: Request,
    file: UploadFile = File(description="Message vocal : wav, mp3, m4a, ogg, webm... (60 s max). Converti en WAV côté serveur."),
    session_id: Optional[str] = Form(default=None),
    language: Language = Form(
        default=DEFAULT_LANGUAGE,
        description="Langue parlée par l'utilisateur ET de la réponse : fr, en ou wo (wolof).",
    ),
    user_id: str = Depends(rate_limit),
    db: Database = Depends(get_db),
):
    """
    Message vocal : envoyer le fichier audio (wav, mp3, m4a, ogg, webm...) en
    multipart/form-data (champ `file`) ; il est converti côté serveur.
    Réponse JSON : texte, transcription et `audio_base64` (l'audio de la réponse, au
    format WAV encodé en base64). Le texte seul passe par POST /chat.
    """
    started = time.perf_counter()
    logger.info(
        "VOCAL reçu de user=%s langue=%s : fichier=%r type=%s",
        user_id,
        language,
        file.filename,
        file.content_type,
    )
    # Taille plafonnée : en-tête d'abord, puis lecture par morceaux.
    max_bytes = settings.voice_max_seconds * 48000 * 2 + 4096
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes + 8192:
        raise HTTPException(status_code=413, detail="Message vocal trop volumineux.")
    body = bytearray()
    while chunk := await file.read(65536):
        body.extend(chunk)
        if len(body) > max_bytes:
            raise HTTPException(status_code=413, detail="Message vocal trop volumineux.")

    try:
        # Décodage FFmpeg (CPU) : hors de la boucle asyncio.
        pcm, sample_rate = await run_in_threadpool(to_pcm, bytes(body), settings.voice_max_seconds)
    except AudioError as exc:
        logger.warning("audio refusé (%s octets reçus) : %s", len(body), exc)
        raise HTTPException(status_code=422, detail=str(exc)) from None
    logger.info(
        "audio converti : %d octets reçus -> %.1f s de PCM %d Hz",
        len(body),
        len(pcm) / 2 / sample_rate,
        sample_rate,
    )

    user = await run_in_threadpool(_load_user, db, user_id)
    setup = _role_setup(user)
    if setup is None:
        raise HTTPException(status_code=403, detail=NO_ROLE_MESSAGE)
    tools, system_prompt = setup

    history, session_id = await run_in_threadpool(_open_session, db, user_id, session_id)

    result = await ask_ai_voice(
        db, user_id, pcm, sample_rate, tools, system_prompt, history, language
    )

    if result.pop("unavailable", False):
        logger.error("VOCAL : Gemini indisponible -> réponse HTTP 503")
        raise _service_unavailable(result["response"])
    if not result.pop("ok", False):
        logger.error("VOCAL en échec après %.1fs : %s", time.perf_counter() - started, result["response"])
        raise HTTPException(status_code=502, detail=result["response"])

    transcript = result.pop("transcript", "")
    audio = result.pop("audio")
    logger.info(
        "VOCAL terminé en %.1fs : l'utilisateur a dit %s | réponse %s | outils=%s | WAV %d octets",
        time.perf_counter() - started,
        clip(transcript),
        clip(result["response"]),
        [t["name"] for t in result["tools_used"]],
        len(audio),
    )
    # Les échanges vocaux sont mémorisés en texte (transcriptions), comme le chat.
    history = history + [
        {"role": "user", "content": transcript or "(message vocal)"},
        {"role": "assistant", "content": result["response"]},
    ]
    await run_in_threadpool(
        session_service.save_history, db, session_id, user_id, history
    )
    logger.info("session %s enregistrée (%d messages)", session_id, len(history))

    return VoiceChatResponse(
        session_id=session_id,
        audio_base64=base64.b64encode(audio).decode("ascii"),
        transcript=transcript,
        **result,
    )
