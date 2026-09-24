import json
from typing import Any

import anthropic
from pymongo.database import Database

from app.ai.tools import TOOL_FUNCTIONS
from app.config import settings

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

_client = anthropic.Anthropic(api_key=settings.anthropic_api_key)


def _execute_tool(db: Database, user_id: str, tool_name: str, tool_input: dict) -> Any:
    func = TOOL_FUNCTIONS.get(tool_name)
    if func is None:
        return {"error": f"Outil inconnu : {tool_name}"}
    try:
        return func(db, user_id, **tool_input)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"Erreur lors de l'exécution de l'outil : {exc}"}


def _with_cache_breakpoint(tools: list[dict]) -> list[dict]:
    """
    Marque le dernier outil de la liste avec un point de cache (cache_control).
    Anthropic met alors en cache tout ce qui précède ce point (system + tous
    les outils) : les appels suivants avec le même contenu ne paient que
    ~10% du prix normal pour cette portion, au lieu de la repayer en entier.
    Ne modifie jamais la liste d'origine (on copie avant de modifier).
    """
    if not tools:
        return tools
    tools_copy = [dict(t) for t in tools]
    tools_copy[-1]["cache_control"] = {"type": "ephemeral"}
    return tools_copy


def ask_ai(
    db: Database,
    user_id: str,
    message: str,
    tools: list[dict],
    system_prompt: str,
) -> dict:
    """
    Envoie le message au modèle avec le jeu d'outils fourni (spécifique au
    rôle de l'utilisateur), exécute les outils que le modèle choisit
    d'appeler, et renvoie sa réponse finale.
    """
    messages: list[dict] = [{"role": "user", "content": message}]
    tools_used: list[dict] = []

    # Le system prompt et les outils sont identiques à chaque appel pour un
    # même rôle : on les prépare une seule fois avec un point de cache.
    cached_tools = _with_cache_breakpoint(tools)
    cached_system = [
        {
            "type": "text",
            "text": system_prompt,
            "cache_control": {"type": "ephemeral"},
        }
    ]

    for _ in range(MAX_TOOL_ITERATIONS):
        response = _client.messages.create(
            model=settings.anthropic_model,
            max_tokens=1024,
            system=cached_system,
            tools=cached_tools,
            messages=messages,
        )

        if response.stop_reason != "tool_use":
            final_text = "".join(
                block.text for block in response.content if block.type == "text"
            )
            return {"response": final_text, "tools_used": tools_used}

        # Le modèle veut appeler un ou plusieurs outils : on les exécute.
        messages.append({"role": "assistant", "content": response.content})

        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                result = _execute_tool(db, user_id, block.name, block.input)
                tools_used.append({"name": block.name, "input": block.input})
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result, default=str, ensure_ascii=False),
                    }
                )

        messages.append({"role": "user", "content": tool_results})

    return {
        "response": "Désolé, je n'ai pas réussi à traiter votre demande. Réessayez avec une question plus précise.",
        "tools_used": tools_used,
    }