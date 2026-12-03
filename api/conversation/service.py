# api/conversation/service.py
"""One user message in, one stored turn out.

The turn runs in three phases, and the phase boundaries are the whole point:

    1. READ    load the history, then release the connection
    2. RUN     call the model, holding no connection at all
    3. WRITE   insert every new message in one transaction

Phase 2 can take thirty seconds across several model calls. A connection
held open across it is a connection out of the pool doing nothing, and
enough concurrent chats will exhaust the pool and stall requests that have
no model call to make. So the read commits before the run starts.

Phase 3 is all-or-nothing. A run that fails writes nothing — not even the
user's question. That is the deliberate trade: the user retypes a message,
which is annoying, instead of staring at a conversation where their question
sits with no answer and never will, which looks broken.
"""
from __future__ import annotations

import uuid as uuid_pkg
from dataclasses import dataclass

from datetime import datetime

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from harness.agent import run
from harness.mapping import message_to_row, new_messages, rows_to_transcript
from harness.messages import Message as HarnessMessage

from api.core.agent import SYSTEM_PROMPT, get_provider, get_registry
from api.conversation.models import Message as MessageRow, MessageRole, Session


#: Longest title the list returns. The sidebar ellipsizes to fit anyway;
#: this only stops a pasted essay from riding along in every list response.
TITLE_MAX = 80
UNTITLED = "New chat"


@dataclass
class SessionListing:
    session_id: uuid_pkg.UUID
    title: str
    created_at: datetime
    updated_at: datetime


def title_from(text: str | None) -> str:
    """The first non-blank line of ``text``, cut to TITLE_MAX."""
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    if not line:
        return UNTITLED
    return line if len(line) <= TITLE_MAX else line[:TITLE_MAX - 1] + "…"


async def list_sessions(db: AsyncSession,
                        user_uuid: uuid_pkg.UUID) -> list[SessionListing]:
    """The user's conversations, most recently active first.

    Sessions with no messages are left out: POST /session creates one before
    the first message is sent, and a failed first turn writes nothing, so an
    empty session is not a conversation anyone had.
    """
    # Newest message per session. An inner join on this is what drops the
    # empty sessions.
    last = (
        select(col(MessageRow.session_id).label("session_id"),
               func.max(col(MessageRow.created_at)).label("updated_at"))
        .group_by(col(MessageRow.session_id))
        .subquery()
    )
    # The first user row per session is the opening question: tool results
    # are also role "user", but always come after it. created_at breaks ties
    # for legacy rows, which all have position 0.
    first = (
        select(col(MessageRow.session_id).label("session_id"),
               col(MessageRow.content).label("content"))
        .where(col(MessageRow.role) == MessageRole.user)
        .distinct(col(MessageRow.session_id))
        .order_by(col(MessageRow.session_id), col(MessageRow.position),
                  col(MessageRow.created_at))
        .subquery()
    )
    result = await db.exec(
        select(col(Session.session_id), col(Session.created_at),
               last.c.updated_at, first.c.content)
        .join(last, last.c.session_id == col(Session.session_id))
        .outerjoin(first, first.c.session_id == col(Session.session_id))
        .where(col(Session.user_uuid) == user_uuid)
        .order_by(last.c.updated_at.desc())
    )
    return [
        SessionListing(session_id=sid, title=title_from(content),
                       created_at=created, updated_at=updated)
        for sid, created, updated, content in result.all()
    ]


@dataclass
class Turn:
    """What the route needs to build its response."""

    answer: str
    stored: list[MessageRow]


def _to_row(message: HarnessMessage, session_id: uuid_pkg.UUID,
            position: int) -> MessageRow:
    """Column values to an ORM object, with the two coercions the table needs.

    The harness deals in strings; the table wants a UUID and an enum member.
    SQLModel with table=True skips Pydantic validation, so nothing converts
    these for you: a str in the UUID column reaches asyncpg as a str, and a
    str in the role column leaves the in-memory object disagreeing with its
    own type annotation.
    """
    values = message_to_row(message, session_id, position)
    values["message_id"] = uuid_pkg.UUID(values["message_id"])
    values["role"] = MessageRole(values["role"])
    return MessageRow(**values)


async def load_rows(db: AsyncSession,
                    session_id: uuid_pkg.UUID) -> list[MessageRow]:
    """The conversation so far, in the one true order.

    Ordered by (position, created_at). position alone would be enough for
    rows this code wrote; created_at is the tiebreaker for any row written
    before position existed, where it is 0 for the whole conversation.
    """
    result = await db.exec(
        select(MessageRow)
        .where(MessageRow.session_id == session_id)
        .order_by(col(MessageRow.position), col(MessageRow.created_at))
    )
    return list(result.all())


async def answer_turn(db: AsyncSession, session_id: uuid_pkg.UUID,
                      user_text: str) -> Turn:
    # ── 1. read ──────────────────────────────────────────────────────────
    rows = await load_rows(db, session_id)
    already_stored = len(rows)
    transcript = rows_to_transcript(rows, system=SYSTEM_PROMPT)

    # Appended in memory only. It is written in phase 3 along with the
    # answer, so the pair lands together or not at all.
    transcript.append(HarnessMessage.user_text(user_text))

    # Hand the connection back before the slow part. Nothing is pending, so
    # this commits an empty transaction and ends the implicit one the SELECT
    # opened.
    await db.commit()

    # ── 2. run ───────────────────────────────────────────────────────────
    # run() is synchronous and the Anthropic client blocks on the socket.
    # Called directly from an async def it would block the event loop and
    # freeze every other request in the process. run_in_threadpool hands it
    # to a worker thread.
    #
    # user_message=None because the transcript already ends with the
    # question. Passing the text as well would append it twice and show the
    # model its own prompt in duplicate.
    answer = await run_in_threadpool(
        run,
        provider=get_provider(),
        registry=get_registry(),
        user_message=None,
        transcript=transcript,
    )

    # ── 3. write ─────────────────────────────────────────────────────────
    # Everything the run added: the user's question, each assistant turn,
    # each tool result. Positions carry on from where the stored rows ended.
    stored = [
        _to_row(message, session_id, already_stored + i)
        for i, message in enumerate(new_messages(transcript, already_stored))
    ]
    db.add_all(stored)
    await db.commit()

    return Turn(answer=answer, stored=stored)