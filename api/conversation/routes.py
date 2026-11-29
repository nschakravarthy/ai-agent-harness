import uuid as uuid_pkg

from fastapi import Depends, Header, HTTPException, Request
from fastapi.routing import APIRouter
from sqlalchemy import select
from sqlmodel import col
from sqlmodel.ext.asyncio.session import AsyncSession

from api.conversation.models import Session
from api.conversation.schemas import ChatRequest, ChatResponse, SessionResponse
from api.core.db import get_async_session

router = APIRouter()

# Placeholder until the harness is wired back in: /chat answers with this
# instead of running the agent, and nothing is persisted.
DUMMY_REPLY = "This is a placeholder reply. The agent isn't connected yet."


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
    return (await session.execute(statement)).scalar_one_or_none() is not None

@router.post("/session", response_model=SessionResponse)
async def create_session(request: Request, session: AsyncSession = Depends(get_async_session)):
    new_session = Session(user_uuid=request.state.user)
    session.add(new_session)
    await session.commit()
    await session.refresh(new_session)
    return SessionResponse(session_id=str(new_session.session_id))

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: Request,
    data: ChatRequest,
    x_session_id: str = Header(...),
    session: AsyncSession = Depends(get_async_session),
):
    """
    Return a placeholder reply for this conversation.

    The agent isn't wired in yet, so this validates the session and answers
    with DUMMY_REPLY. Nothing is persisted.
    """
    try:
        session_uuid = uuid_pkg.UUID(x_session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid x-session-id header")

    # 404, not 403: another user's session is indistinguishable from none.
    if not await owns_session(session, session_uuid, request.state.user):
        raise HTTPException(status_code=404, detail="Session not found")

    return ChatResponse(session_id=str(session_uuid), reply=DUMMY_REPLY)
