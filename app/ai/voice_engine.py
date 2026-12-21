"""
Message vocal -> réponse vocale, via l'API Live de Gemini (gemini-3.8-live).

Un échange = une session Live ouverte le temps d'une requête HTTP : on envoie
le clip audio complet, on exécute côté serveur les outils que le modèle
demande (avec le user_id du JWT, comme pour le chat texte), puis on récupère
l'audio de réponse et ses transcriptions.

gemini-3.8-live ne sait répondre qu'en audio : le texte renvoyé vient de la
transcription de sortie.
"""
import asyncio
import json
import time

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pymongo.database import Database
from websockets.exceptions import WebSocketException

from app.ai.audio import OUTPUT_SAMPLE_RATE, pcm_to_wav
from app.ai.languages import DEFAULT_LANGUAGE, language_directive, live_language_code
from app.ai.engine import (
    MAX_TOOL_ITERATIONS,
    UNAVAILABLE_MESSAGE,
    _execute_tool,
    _truncate,
    trim_history,
)
from app.ai.tools import to_gemini_declarations
from app.config import settings
from app.logging_config import clip, get_logger

logger = get_logger("voice")

# L'API Live est documentée en v1beta.
_live_client = genai.Client(
    api_key=settings.gemini_api_key, http_options={"api_version": "v1beta"}
)



def _system_with_history(system_prompt: str, history: list[dict]) -> str:
    """
    Les tours précédents sont ajoutés au system prompt en texte : plus simple et
    plus sûr que d'injecter de l'historique dans une session Live.
    """
    past = trim_history(history)
    if not past:
        return system_prompt
    lines = [
        f"{'Utilisateur' if m['role'] == 'user' else 'Assistant'} : {m['content']}"
        for m in past
    ]
    return (
        system_prompt
        + "\n\nÉchanges précédents de cette conversation (pour le contexte) :\n"
        + "\n".join(lines)
    )


def _build_config(
    tools: list[dict], system_prompt: str, history: list[dict], language: str = DEFAULT_LANGUAGE
) -> types.LiveConnectConfig:
    speech = types.SpeechConfig(language_code=live_language_code(language))
    if settings.voice_name:
        speech.voice_config = types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=settings.voice_name)
        )
    declarations = to_gemini_declarations(tools, blocking=True)
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],  # seul mode supporté
        system_instruction=_system_with_history(system_prompt, history) + language_directive(language),
        tools=[types.Tool(function_declarations=declarations)] if declarations else None,
        speech_config=speech,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        # Clip complet envoyé d'un coup : la détection automatique de fin de
        # parole ne se déclenche pas (testé), on délimite le tour nous-mêmes.
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(disabled=True)
        ),
    )


async def _exchange(
    db: Database,
    user_id: str,
    pcm: bytes,
    sample_rate: int,
    config: types.LiveConnectConfig,
) -> dict:
    audio_out = bytearray()
    said, answered = [], []
    tools_used: list[dict] = []
    tool_rounds = 0
    started = time.perf_counter()

    async with _live_client.aio.live.connect(
        model=settings.gemini_live_model, config=config
    ) as session:
        logger.info(
            "session Live ouverte (%s) en %.1fs, envoi de %.1f s d'audio",
            settings.gemini_live_model,
            time.perf_counter() - started,
            len(pcm) / 2 / sample_rate,
        )
        await session.send_realtime_input(activity_start=types.ActivityStart())
        await session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={sample_rate}")
        )
        await session.send_realtime_input(activity_end=types.ActivityEnd())

        async for message in session.receive():
            if message.tool_call:
                tool_rounds += 1
                if tool_rounds > MAX_TOOL_ITERATIONS:
                    break
                responses = []
                for call in message.tool_call.function_calls:
                    args = dict(call.args or {})
                    logger.info("le modèle demande l'outil %s(%s)", call.name, args)
                    result = await asyncio.to_thread(
                        _execute_tool, db, user_id, call.name, args
                    )
                    tools_used.append({"name": call.name, "input": args})
                    responses.append(
                        types.FunctionResponse(
                            id=call.id,
                            name=call.name,
                            response={
                                "result": _truncate(
                                    json.dumps(result, default=str, ensure_ascii=False)
                                )
                            },
                        )
                    )
                await session.send_tool_response(function_responses=responses)
                continue

            content = message.server_content
            if content is None:
                continue
            if content.model_turn:
                for part in content.model_turn.parts or []:
                    if part.inline_data and part.inline_data.data:
                        audio_out.extend(part.inline_data.data)
            if content.input_transcription and content.input_transcription.text:
                said.append(content.input_transcription.text)
            if content.output_transcription and content.output_transcription.text:
                answered.append(content.output_transcription.text)
            if content.turn_complete:
                break

    text = "".join(answered).strip()
    logger.info(
        "échange Live terminé en %.1fs : entendu %s | dit %s | audio %d octets",
        time.perf_counter() - started,
        clip("".join(said).strip()),
        clip(text),
        len(audio_out),
    )
    if not audio_out:
        logger.warning("aucun audio reçu : le modèle n'a pas répondu (audio proactif ?)")
        # Le modèle peut décider de ne pas répondre (audio proactif).
        return {
            "response": "Je n'ai pas compris votre message vocal. Pouvez-vous répéter ?",
            "tools_used": tools_used,
            "ok": False,
        }
    return {
        "response": text,
        "tools_used": tools_used,
        "ok": True,
        "audio": pcm_to_wav(bytes(audio_out), OUTPUT_SAMPLE_RATE),
        "transcript": "".join(said).strip(),
    }


async def ask_ai_voice(
    db: Database,
    user_id: str,
    pcm: bytes,
    sample_rate: int,
    tools: list[dict],
    system_prompt: str,
    history: list[dict] | None = None,
    language: str = DEFAULT_LANGUAGE,
) -> dict:
    """
    Retourne {"response", "tools_used", "ok"} et, en cas de succès, "audio"
    (WAV, bytes) et "transcript" (ce que l'utilisateur a dit).
    """
    logger.info("langue de l'échange vocal : %s (code voix %s)", language, live_language_code(language))
    config = _build_config(tools, system_prompt, history or [], language)
    try:
        return await asyncio.wait_for(
            _exchange(db, user_id, pcm, sample_rate, config),
            timeout=settings.voice_timeout_seconds,
        )
    except (genai_errors.APIError, WebSocketException, asyncio.TimeoutError, OSError) as exc:
        logger.error(
            "session Live en échec (%s) : %s",
            type(exc).__name__,
            exc or f"délai de {settings.voice_timeout_seconds}s dépassé",
        )
        return {
            "response": UNAVAILABLE_MESSAGE,
            "tools_used": [],
            "ok": False,
            "unavailable": True,
        }
