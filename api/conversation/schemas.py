from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SessionResponse(BaseModel):
    session_id: str


class ChatRequest(BaseModel):
    # forbid: a frontend sending "mesage" gets a 422 naming the unknown
    # field, instead of a confusing "message: field required".
    model_config = ConfigDict(extra="forbid")

    # Bounded on purpose. Every message is re-sent on every later turn of
    # every later run, so one pasted novel is a cost that keeps recurring.
    message: str = Field(min_length=1, max_length=8000)


class MessageOut(BaseModel):
    """One stored message. Branch the UI on `kind`, not `role`."""

    message_id: str
    role: str
    kind: str
    content: str
    position: int
    created_at: datetime


class SessionSummary(BaseModel):
    """One conversation in the user's list."""

    session_id: str
    # The first line of the user's first message, shortened. Derived on read,
    # so there is no column to keep in step.
    title: str
    created_at: datetime
    # The newest message's time, not the session row's own updated_at,
    # which nothing touches when a turn is stored.
    updated_at: datetime


class ChatResponse(BaseModel):
    session_id: str
    # Always set now that the turn really runs. Kept optional so the field
    # contract does not change under a client that still guards for None.
    reply: str | None = None
    # Every row this turn created, oldest first: the user's own message,
    # each tool call, each result, and the answer. Defaulted to empty so a
    # client that ignores it is unaffected.
    messages: list[MessageOut] = []