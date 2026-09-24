from fastapi import APIRouter, Depends, HTTPException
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
from app.database import get_db
from app.models import ChatRequest, ChatResponse
from app.services.user_service import get_user, has_role

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def chat(request: ChatRequest, db: Database = Depends(get_db)):
    user = get_user(db, request.user_id)

    if user is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if has_role(user, "ADMIN"):
        tools = ADMIN_TOOLS
        system_prompt = ADMIN_SYSTEM_PROMPT
    elif has_role(user, "PROPRIETAIRE"):
        tools = PROPRIETAIRE_TOOLS
        system_prompt = PROPRIETAIRE_SYSTEM_PROMPT
    elif has_role(user, "AGENT"):
        tools = AGENT_TOOLS
        system_prompt = AGENT_SYSTEM_PROMPT
    elif has_role(user, "AGRICULTEUR"):
        tools = AGRICULTEUR_TOOLS
        system_prompt = AGRICULTEUR_SYSTEM_PROMPT
    else:
        return ChatResponse(
            response=(
                "Ce chatbot ne répond actuellement qu'aux questions des "
                "propriétaires, des agents, des administrateurs et des "
                "agriculteurs. Votre compte n'a pas l'un de ces rôles."
            ),
            tools_used=None,
        )

    result = ask_ai(db, request.user_id, request.message, tools, system_prompt)
    return ChatResponse(**result)