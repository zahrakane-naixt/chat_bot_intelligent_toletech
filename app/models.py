from typing import Any, Optional

from pydantic import BaseModel


class ChatRequest(BaseModel):
    user_id: str
    message: str


class ChatResponse(BaseModel):
    response: str
    tools_used: Optional[list[dict]] = None