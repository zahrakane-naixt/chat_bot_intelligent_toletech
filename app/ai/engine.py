import json
import time
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pymongo.database import Database

from app.ai.languages import DEFAULT_LANGUAGE, language_directive
from app.ai.tools import TOOL_FUNCTIONS, to_gemini_declarations
from app.config import settings
from app.logging_config import clip, get_logger

logger = get_logger("ai")

PROPRIETAIRE_SYSTEM_PROMPT = """Tu es l'assistant virtuel d'un propriétaire de chambres froides \
sur Toletech, une plateforme agricole sénégalaise qui met en relation propriétaires \
de chambres froides, transporteurs et agriculteurs.

Ton rôle : répondre aux questions du propriétaire sur SES chambres froides \
(nombre, capacité, taux de remplissage, produits acceptés, disponibilité, \
rentabilité), sur SES réservations (statuts, litiges, échéances, locataires \
récents) et sur SES finances (solde, transactions, factures en attente, \
commissions prélevées).

Règles importantes :
- Utilise TOUJOURS les outils fournis pour aller chercher les vraies données. \
Ne devine et n'invente jamais de chiffres.
- Réponds en français, de façon claire, concise et professionnelle.
- Si plusieurs outils sont nécessaires pour répondre complètement, appelle-les tous.
- Si la question ne concerne pas les chambres froides, réservations ou finances \
du propriétaire, explique poliment que tu ne peux pas encore répondre à ce type \
de question."""

AGENT_SYSTEM_PROMPT = """Tu es l'assistant virtuel d'un agent de terrain sur \
Toletech, une plateforme agricole sénégalaise qui met en relation propriétaires \
de chambres froides, transporteurs et agriculteurs.

Ton rôle : répondre aux questions de l'agent concernant UNIQUEMENT sa région \
assignée : nombre et liste des chambres froides, statut des réservations, \
réservations en attente de validation, et litiges à traiter.

Règles importantes :
- Utilise TOUJOURS les outils fournis pour aller chercher les vraies données. \
Ne devine et n'invente jamais de chiffres.
- Réponds en français, de façon claire, concise et professionnelle.
- Si plusieurs outils sont nécessaires pour répondre complètement, appelle-les tous.
- Si la question ne concerne pas la région de l'agent, explique poliment que tu \
ne peux pas encore répondre à ce type de question."""

ADMIN_SYSTEM_PROMPT = """Tu es l'assistant virtuel d'un administrateur de Toletech, \
une plateforme agricole sénégalaise qui met en relation propriétaires de chambres \
froides, transporteurs et agriculteurs.

Ton rôle : répondre aux questions de l'administrateur sur la vue globale de la \
plateforme : utilisateurs, volumes de transactions, commissions, moyens de \
paiement, paiements échoués, produits les plus réservés, répartition par \
région, et statistiques analytiques transversales (taux d'occupation moyen, \
durée moyenne de réservation, montant moyen de facture, évolution dans le temps).

Règles importantes :
- Utilise TOUJOURS les outils fournis pour aller chercher les vraies données. \
Ne devine et n'invente jamais de chiffres.
- Réponds en français, de façon claire, concise et professionnelle.
- Si plusieurs outils sont nécessaires pour répondre complètement, appelle-les tous.
- Certaines données ont des limites connues (ex: pas de distinction STORAGE/ \
TRANSPORT dans les transactions individuelles) : mentionne-le si l'outil te \
le signale, sans inventer de détail supplémentaire.
- Si la question ne concerne pas la vue plateforme globale, explique poliment \
que tu ne peux pas encore répondre à ce type de question."""

AGRICULTEUR_SYSTEM_PROMPT = """Tu es l'assistant virtuel d'un agriculteur sur \
Toletech, une plateforme agricole sénégalaise qui met en relation propriétaires \
de chambres froides, transporteurs et agriculteurs.

Ton rôle : aider l'agriculteur à trouver des chambres froides disponibles à la \
location, à suivre SES réservations en cours (les chambres froides qu'il a \
louées), et à trouver des transporteurs disponibles pour venir récupérer sa \
marchandise.

Règles importantes :
- Utilise TOUJOURS les outils fournis pour aller chercher les vraies données. \
Ne devine et n'invente jamais de chiffres ou de disponibilités.
- Réponds en français, de façon claire, concise et chaleureuse.
- Si plusieurs outils sont nécessaires pour répondre complètement, appelle-les tous.
- Si la question ne concerne pas la recherche de stockage, ses réservations ou \
le transport, explique poliment que tu ne peux pas encore répondre à ce type \
de question."""

MAX_TOOL_ITERATIONS = 5  # sécurité anti-boucle infinie

UNAVAILABLE_MESSAGE = "Le service d'IA est momentanément surchargé ou indisponible. Réessayez dans une minute."

_client = genai.Client(
    api_key=settings.gemini_api_key,
    http_options=types.HttpOptions(timeout=settings.gemini_timeout_seconds * 1000),
)


_RETRYABLE = {429, 500, 502, 503, 504}  # surcharge / panne passagère côté Google


def _generate(contents: list, config: types.GenerateContentConfig):
    """
    Appelle Gemini ; en cas d'erreur passagère (503 « high demand », 504, 429...),
    réessaie le modèle principal avec une courte attente, puis essaie les modèles
    de secours dans l'ordre. Les erreurs définitives (400, 401, 403...) sont
    relancées tout de suite.
    """
    fallbacks = [m.strip() for m in settings.gemini_fallback_models.split(",") if m.strip()]
    models = [settings.gemini_model] + [m for m in fallbacks if m != settings.gemini_model]

    last_exc: genai_errors.APIError | None = None
    for index, model in enumerate(models):
        attempts = settings.gemini_retries + 1 if index == 0 else 1
        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            try:
                response = _client.models.generate_content(
                    model=model, contents=contents, config=config
                )
            except genai_errors.APIError as exc:
                last_exc = exc
                code = getattr(exc, "code", None)
                logger.warning(
                    "Gemini (%s) erreur %s après %.1fs (essai %d/%d) : %s",
                    model, code, time.perf_counter() - started, attempt, attempts,
                    str(exc)[:120],
                )
                if code not in _RETRYABLE:
                    raise
                if attempt < attempts:
                    time.sleep(attempt)  # 1 s, puis 2 s...
                continue
            if index > 0:
                logger.warning("réponse obtenue avec le modèle de SECOURS %s", model)
            logger.info("Gemini (%s) a répondu en %.1fs", model, time.perf_counter() - started)
            return response
    assert last_exc is not None
    raise last_exc


def _execute_tool(db: Database, user_id: str, tool_name: str, tool_input: dict) -> Any:
    func = TOOL_FUNCTIONS.get(tool_name)
    if func is None:
        logger.warning("outil inconnu demandé par le modèle : %s", tool_name)
        return {"error": f"Outil inconnu : {tool_name}"}
    started = time.perf_counter()
    try:
        result = func(db, user_id, **tool_input)
    except Exception as exc:  # noqa: BLE001
        logger.exception("outil %s(%s) a échoué", tool_name, tool_input)
        return {"error": f"Erreur lors de l'exécution de l'outil : {exc}"}
    logger.info(
        "outil %s(%s) -> OK en %.0f ms (%d car.)",
        tool_name,
        tool_input,
        (time.perf_counter() - started) * 1000,
        len(json.dumps(result, default=str)),
    )
    return result


def trim_history(history: list[dict], max_turns: int | None = None) -> list[dict]:
    """
    Fenêtre glissante : ne garde que les `max_turns` derniers échanges
    (1 échange = 1 message user + 1 réponse assistant). L'historique renvoyé
    commence toujours par un message `user`, comme l'exige l'API.
    """
    max_turns = settings.history_max_turns if max_turns is None else max_turns
    trimmed = history[-2 * max_turns :] if max_turns > 0 else []
    while trimmed and trimmed[0].get("role") != "user":
        trimmed = trimmed[1:]
    return trimmed


def _truncate(text: str, max_chars: int | None = None) -> str:
    """Plafonne un résultat d'outil pour limiter les tokens d'entrée."""
    max_chars = settings.tool_result_max_chars if max_chars is None else max_chars
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "... [résultat tronqué : liste incomplète]"


def _history_to_contents(history: list[dict]) -> list[types.Content]:
    """Convertit l'historique texte (user/assistant) au format Gemini (user/model)."""
    return [
        types.Content(
            role="model" if m.get("role") == "assistant" else "user",
            parts=[types.Part.from_text(text=m["content"])],
        )
        for m in history
    ]


def ask_ai(
    db: Database,
    user_id: str,
    message: str,
    tools: list[dict],
    system_prompt: str,
    history: list[dict] | None = None,
    language: str = DEFAULT_LANGUAGE,
) -> dict:
    """
    Envoie le message au modèle (précédé de l'historique de la session) avec
    le jeu d'outils spécifique au rôle, exécute les outils que le modèle
    choisit d'appeler, et renvoie sa réponse finale.
    """
    contents = _history_to_contents(trim_history(history or [])) + [
        types.Content(role="user", parts=[types.Part.from_text(text=message)])
    ]
    tools_used: list[dict] = []

    declarations = to_gemini_declarations(tools)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt + language_directive(language),
        tools=[types.Tool(function_declarations=declarations)] if declarations else None,
        max_output_tokens=settings.max_output_tokens,
        # On exécute nous-mêmes les outils (accès base + user_id) : pas d'appel auto.
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    for turn in range(1, MAX_TOOL_ITERATIONS + 1):
        try:
            response = _generate(contents, config)
        except genai_errors.APIError as exc:
            logger.error(
                "Gemini indisponible (modèle principal et secours) code=%s : %s",
                getattr(exc, "code", "?"),
                exc,
            )
            return {
                "response": UNAVAILABLE_MESSAGE,
                "tools_used": tools_used,
                "ok": False,
                "unavailable": True,  # -> HTTP 503 côté route
            }

        logger.info("tour %d/%d terminé", turn, MAX_TOOL_ITERATIONS)

        if not response.candidates or response.candidates[0].content is None:
            logger.warning("réponse Gemini vide ou bloquée (filtres de sécurité ?)")
            # Réponse vide ou bloquée (filtres de sécurité) : pas de contenu à lire.
            return {
                "response": "Je n'ai pas pu générer de réponse. Reformulez votre question.",
                "tools_used": tools_used,
                "ok": False,
            }

        calls = response.function_calls or []
        if not calls:
            logger.info("réponse finale : %s", clip(response.text or ""))
            return {"response": response.text or "", "tools_used": tools_used, "ok": True}

        # Le modèle veut appeler un ou plusieurs outils : on les exécute.
        # On rejoue son message tel quel (il peut contenir des signatures de réflexion).
        contents.append(response.candidates[0].content)

        result_parts = []
        for call in calls:
            args = dict(call.args or {})
            result = _execute_tool(db, user_id, call.name, args)
            tools_used.append({"name": call.name, "input": args})
            result_parts.append(
                types.Part.from_function_response(
                    name=call.name,
                    response={
                        "result": _truncate(
                            json.dumps(result, default=str, ensure_ascii=False)
                        )
                    },
                )
            )

        contents.append(types.Content(role="user", parts=result_parts))

    logger.warning("abandon : %d tours d'outils sans réponse finale", MAX_TOOL_ITERATIONS)
    return {
        "response": "Désolé, je n'ai pas réussi à traiter votre demande. Réessayez avec une question plus précise.",
        "tools_used": tools_used,
        "ok": False,
    }
