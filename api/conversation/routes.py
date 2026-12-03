import logging
import uuid as uuid_pkg

from fastapi import Depends, Header, HTTPException, Request
from fastapi.routing import APIRouter
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from api.conversation import service
from api.conversation.models import Session
from api.conversation.schemas import (
    ChatRequest,
    ChatResponse,
    MessageOut,
    SessionResponse,
    SessionSummary,
)
from api.core.db import get_async_session

log = logging.getLogger(__name__)
router = APIRouter()

async def owns_session(session: AsyncSession,
                       session_id: uuid_pkg.UUID,
                       user_uuid: uuid_pkg.UUID) -> bool:
    """Whether ``session_id`` exists and belongs to ``user_uuid``.

    One answer for both cases on purpose: a caller must not be able to tell
    another user's session from one that does not exist.
    """
    statement = select(col(Session.session_id)).where(
        col(Session.session_id) == session_id,
        col(Session.user_uuid) == user_uuid,
    )
    return (await session.exec(statement)).first() is not None

def _to_out(row) -> MessageOut:
    """One stored row as the client sees it.

    `kind` is the first block's kind, and it is what the UI should branch
    on — not `role`. A tool result is stored with role "user" because that
    is where providers expect results to come back, so a UI that renders
    every "user" row as a chat bubble will show tool output as something
    the person appears to have typed.
    """
    # blocks is NOT NULL DEFAULT '[]', so a pre-migration row can be empty.
    kind = row.blocks[0]["kind"] if row.blocks else "text"
    return MessageOut(
        message_id=str(row.message_id),
        role=row.role.value if hasattr(row.role, "value") else row.role,
        kind=kind,
        content=row.content,
        position=row.position,
        created_at=row.created_at,
    )

@router.post("/session", response_model=SessionResponse)
async def create_session(request: Request,
                         session: AsyncSession = Depends(get_async_session)):
    new_session = Session(user_uuid=request.state.user)
    session.add(new_session)
    await session.commit()
    await session.refresh(new_session)
    return SessionResponse(session_id=str(new_session.session_id))

@router.get("/sessions", response_model=list[SessionSummary])
async def list_sessions(request: Request,
                        session: AsyncSession = Depends(get_async_session)):
    """The caller's conversations, most recently active first."""
    return [
        SessionSummary(session_id=str(s.session_id), title=s.title,
                       created_at=s.created_at, updated_at=s.updated_at)
        for s in await service.list_sessions(session, request.state.user)
    ]

@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
async def session_messages(session_id: uuid_pkg.UUID, request: Request,
                           session: AsyncSession = Depends(get_async_session)):
    """Every stored message of one conversation, oldest first.

    All rows, tool calls and results included; the client decides what to
    show, by `kind`.
    """
    # 404, not 403: another user's session is indistinguishable from none.
    if not await owns_session(session, session_id, request.state.user):
        raise HTTPException(status_code=404, detail="Session not found")
    return [_to_out(r) for r in await service.load_rows(session, session_id)]

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: Request,
    data: ChatRequest,
    x_session_id: str = Header(...),
    session: AsyncSession = Depends(get_async_session),
):
    """Run one turn of the conversation and persist it.

    The whole turn lives in this one request: the question, however many
    tool calls the model makes, and the answer. It either returns a
    complete turn or changes nothing.
    """
    try:
        session_uuid = uuid_pkg.UUID(x_session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid x-session-id header")

    # 404, not 403: another user's session is indistinguishable from none.
    if not await owns_session(session, session_uuid, request.state.user):
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        turn = await service.answer_turn(session, session_uuid, data.message)
    except Exception:
        # Broad on purpose, and temporary. The harness has no error taxonomy
        # yet — a 529 from the provider, a dropped socket and the iteration
        # cap all arrive here as plain exceptions. What matters today is that
        # the turn wrote nothing, so the client can retry safely. Narrowing
        # this is the errors-and-retries work.
        #
        # The rollback matters: without it this session stays poisoned and
        # the next request on it fails too.
        await session.rollback()
        log.exception("turn failed for session %s", session_uuid)
        raise HTTPException(
            status_code=502,
            detail="The assistant is unavailable. Please try again.")

    return ChatResponse(
        session_id=str(session_uuid),
        reply=turn.answer,
        messages=[_to_out(r) for r in turn.stored],
    )