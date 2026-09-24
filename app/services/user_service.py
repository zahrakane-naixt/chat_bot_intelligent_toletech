from typing import Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database


def get_user(db: Database, user_id: str) -> Optional[dict]:
    """Retourne le document utilisateur, ou None si l'id est invalide/inexistant."""
    try:
        oid = ObjectId(user_id)
    except InvalidId:
        return None
    return db.users.find_one({"_id": oid})


def has_role(user: dict, role: str) -> bool:
    return role in (user.get("roles") or [])