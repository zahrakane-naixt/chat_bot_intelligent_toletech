"""Journalisation de l'application (logger "toletech.*", affiché dans le terminal d'uvicorn)."""
import logging
import sys

from app.config import settings

_ROOT = "toletech"


def setup_logging() -> None:
    root = logging.getLogger(_ROOT)
    if root.handlers:  # déjà configuré (rechargement uvicorn, tests)
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s", "%H:%M:%S")
    )
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"{_ROOT}.{name}")


def clip(text: object, limit: int = 300) -> str:
    """
    Texte d'un utilisateur ou du modèle, prêt à être journalisé : tronqué, sans
    retours à la ligne, et masqué si LOG_MESSAGES=false (données personnelles).
    """
    if not settings.log_messages:
        return "<masqué>"
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


setup_logging()  # configuré dès le premier import (avant les logs de démarrage)
