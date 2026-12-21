from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import get_db
from app.logging_config import get_logger, setup_logging
from app.routers import chat, dev
from app.services import session_service


setup_logging()
logger = get_logger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    session_service.ensure_indexes(get_db())
    logger.info(
        "Démarrage : base=%s | texte=%s | vocal=%s | outils dev (/dev)=%s | logs de messages=%s",
        settings.db_name,
        settings.gemini_model,
        settings.gemini_live_model,
        "oui" if settings.enable_dev_token else "non",
        "oui" if settings.log_messages else "non",
    )
    yield


app = FastAPI(
    title="Toletech Chatbot API",
    description="Chatbot pour interroger les données des propriétaires (chambres froides).",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,  # Bearer token, pas de cookie
)

app.include_router(chat.router)

# Outils de développement (jamais en production, voir app/routers/dev.py)
if settings.enable_dev_token:
    app.include_router(dev.router)
if settings.enable_dev_token:
    app.include_router(dev.ui_router)


@app.get("/")
def root():
    return {"status": "ok", "service": "toletech-chatbot"}
