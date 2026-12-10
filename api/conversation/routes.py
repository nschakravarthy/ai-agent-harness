import logging
import uuid as uuid_pkg

from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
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
from api.conversation.sse import USER_MESSAGES, sse_stream
from api.core.agent import SYSTEM_PROMPT, get_async_provider, get_registry
from api.core.db import get_async_session
from harness.agent import arun
from harness.errors import HarnessError
from harness.mapping import new_messages, rows_to_transcript
from harness.messages import Message as HarnessMessage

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
    except HarnessError as exc:
        await session.rollback()
        log.warning("turn failed: %s: %s", type(exc).__name__, exc)
        status = (503 if exc.retryable else 400)
        raise HTTPException(status_code=status, detail=USER_MESSAGES.get(type(exc), "The assistant is unavailable."))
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

@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    data: ChatRequest,
    x_session_id: str = Header(...),
    session: AsyncSession = Depends(get_async_session),
):
    """Run one turn, streaming it, then persist it.

    Note what changed about atomicity. In /chat the turn was written before
    the user saw anything, so a failed write meant a retyped message. Here
    the answer has already been read by the time the write happens, so a
    failed write means the user saw something that will not be there on
    reload. That is the price of streaming, and the "done" frame is only
    sent after the commit succeeds so the client can tell the difference.
    """
    try:
        session_uuid = uuid_pkg.UUID(x_session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid x-session-id header")

    if not await owns_session(session, session_uuid, request.state.user):
        raise HTTPException(status_code=404, detail="Session not found")

    # Phase 1, as before: read, then hand the connection back before the
    # slow part. Still the right shape — more so, because a streamed turn
    # holds the request open for longer, not less.
    rows = await service.load_rows(session, session_uuid)
    already_stored = len(rows)
    transcript = rows_to_transcript(rows, system=SYSTEM_PROMPT)
    transcript.append(HarnessMessage.user_text(data.message))
    await session.commit()

    def make_run(on_event):
        return arun(
            provider=get_async_provider(),
            registry=get_registry(),
            user_message=None,
            transcript=transcript,
            on_event=on_event,
        )

    async def persist() -> None:
        """Phase 3, after the stream. Same write as /chat."""
        stored = [
            service._to_row(message, session_uuid, already_stored + i)
            for i, message in enumerate(
                new_messages(transcript, already_stored))
        ]
        session.add_all(stored)
        await session.commit()

    return StreamingResponse(
        sse_stream(make_run, after=persist),
        media_type="text/event-stream",
        headers={
            # Without this an nginx or similar in front of you buffers the
            # whole response and streaming silently stops working in
            # production while still working locally.
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
        },
    )
