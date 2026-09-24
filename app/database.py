from pymongo import MongoClient
from pymongo.database import Database

from app.config import settings

_client: MongoClient | None = None


def get_client() -> MongoClient:
    global _client
    if _client is None:
        _client = MongoClient(settings.mongo_url)
    return _client


def get_db() -> Database:
    """
    Dépendance FastAPI : à utiliser avec Depends(get_db) dans les routes.
    """
    return get_client()[settings.db_name]