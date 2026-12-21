import threading
import time
from collections import defaultdict, deque

import jwt
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.logging_config import get_logger

_bearer = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    # Message volontairement générique : on ne révèle pas pourquoi le token
    # est refusé (expiré, mauvaise signature, claim manquant...).
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentification invalide.",
        headers={"WWW-Authenticate": "Bearer"},
    )


logger = get_logger("auth")


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """
    Valide le JWT du backend Toletech et retourne l'id de l'utilisateur.
    L'algorithme est imposé par la config (jamais lu dans le token : bloque
    l'attaque `alg: none`) et un token sans expiration est refusé.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        logger.warning("401 : en-tête Authorization absent ou sans schéma Bearer")
        raise _unauthorized()

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp"]},
            leeway=settings.jwt_leeway_seconds,
        )
    except jwt.PyJWTError as exc:
        # On journalise le motif côté serveur (jamais renvoyé au client).
        logger.warning("401 : token refusé (%s)", type(exc).__name__)
        raise _unauthorized() from None

    raw_id = next(
        (payload[c] for c in settings.jwt_user_id_claims if payload.get(c)), None
    )
    try:
        return str(ObjectId(str(raw_id)))
    except (InvalidId, TypeError):
        logger.warning("401 : aucun identifiant valide dans le token (claims %s)", settings.jwt_user_id_claims)
        raise _unauthorized() from None


# --- Limitation de débit : fenêtre glissante en mémoire ---------------------
# Limite assumée : le compteur est par processus. Avec plusieurs workers la
# limite effective est multipliée ; passer à Redis si nécessaire.
_WINDOW_SECONDS = 60
_hits: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def rate_limit(user_id: str = Depends(get_current_user_id)) -> str:
    now = time.monotonic()
    with _lock:
        hits = _hits[user_id]
        while hits and now - hits[0] >= _WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= settings.rate_limit_per_minute:
            retry_after = max(1, int(_WINDOW_SECONDS - (now - hits[0])) + 1)
            logger.warning("429 : limite de débit atteinte pour user=%s", user_id)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Trop de requêtes. Réessayez dans un instant.",
                headers={"Retry-After": str(retry_after)},
            )
        hits.append(now)
    return user_id


def reset_rate_limits() -> None:
    """Utilisé par les tests."""
    with _lock:
        _hits.clear()
