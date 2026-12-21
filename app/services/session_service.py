from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database

from app.config import settings

COLLECTION = "chat_sessions"


def ensure_indexes(db: Database) -> None:
    """Index TTL : les sessions inactives sont supprimées automatiquement."""
    db[COLLECTION].create_index(
        "updatedAt",
        expireAfterSeconds=settings.session_ttl_days * 86400,
    )


def new_session_id() -> str:
    return str(ObjectId())


def _to_oid(session_id: str) -> Optional[ObjectId]:
    try:
        return ObjectId(session_id)
    except (InvalidId, TypeError):
        return None


def load_history(db: Database, session_id: str, user_id: str) -> list[dict]:
    """
    Retourne l'historique (messages texte user/assistant) de la session.
    Filtre aussi sur user_id : une session n'est jamais lisible par un autre
    utilisateur. Retourne [] si la session est absente ou invalide.
    """
    oid = _to_oid(session_id)
    if oid is None:
        return []
    doc = db[COLLECTION].find_one({"_id": oid, "user_id": user_id})
    return doc.get("messages", []) if doc else []


def save_history(
    db: Database, session_id: str, user_id: str, messages: list[dict]
) -> None:
    """
    Enregistre l'historique. Seuls les tours texte sont conservés, tronqués à
    la fenêtre utile (2 * history_max_turns messages) pour borner la taille.
    """
    oid = _to_oid(session_id)
    if oid is None:
        return
    kept = messages[-2 * settings.history_max_turns :]
    db[COLLECTION].update_one(
        {"_id": oid, "user_id": user_id},
        {
            "$set": {
                "messages": kept,
                "updatedAt": datetime.now(timezone.utc),
            },
            "$setOnInsert": {"user_id": user_id},
        },
        upsert=True,
    )
