import uuid as uuid_pkg
from datetime import datetime

from pydantic import BaseModel

class SessionResponse(BaseModel):
    session_id: str

class ChatRequest(BaseModel):
    message: str

class ChatResponse(BaseModel):
    session_id: str
    # Optional: the /chat stub returns no reply. The client falls back to a
    # placeholder when this is absent.
    reply: str | None = None