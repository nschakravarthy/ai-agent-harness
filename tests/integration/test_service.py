from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from harness.providers.base import ProviderResponse, ToolCallRef
from harness.providers.mock import MockProvider
from harness.tools.registry import ToolRegistry
from harness.tools.std import calc

from api.conversation.models import Message as MessageRow, MessageRole, Session
from api.user.models import User
from api.conversation import service

@pytest.fixture
async def db(pg_url):
    engine = create_async_engine(pg_url)
    async with engine.begin() as c:
        await c.run_sync(SQLModel.metadata.drop_all)
        await c.run_sync(SQLModel.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession,
                               expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


@pytest.fixture
async def owner(db):
    """A real user row, so session.user_uuid's foreign key is satisfied."""
    u = User(email="owner@example.com", hashed_password="x")
    db.add(u)
    await db.commit()
    return u.uuid


@pytest.fixture
async def sid(db, owner):
    """A real session row, so the foreign key is satisfied."""
    s = Session(user_uuid=owner)
    db.add(s)
    await db.commit()
    return s.session_id


def use(monkeypatch, *responses):
    """Swap the real provider for a scripted one. Everything else is real."""
    p = MockProvider(list(responses))
    monkeypatch.setattr(service, "get_provider", lambda: p)
    monkeypatch.setattr(service, "get_registry",
                        lambda: ToolRegistry(tools=[calc]))
    return p


async def test_first_turn_stores_question_and_answer(db, sid, monkeypatch):
    use(monkeypatch, ProviderResponse(text="hello back"))
    turn = await service.answer_turn(db, sid, "hello")
    assert turn.answer == "hello back"
    rows = await service.load_rows(db, sid)
    assert [(r.role, r.position, r.content) for r in rows] == [
        (MessageRole.user, 0, "hello"),
        (MessageRole.agent, 1, "hello back")]


async def test_a_tool_turn_stores_every_block(db, sid, monkeypatch):
    use(monkeypatch,
        ProviderResponse(tool_calls=(
            ToolCallRef(id="t1", name="calc", args={"expression": "2+2"}),)),
        ProviderResponse(text="It is 4."))
    await service.answer_turn(db, sid, "2+2?")
    rows = await service.load_rows(db, sid)
    assert [r.position for r in rows] == [0, 1, 2, 3]
    assert [r.blocks[0]["kind"] for r in rows] == [
        "text", "tool_call", "tool_result", "text"]
    # calc ran: 4 came from the tool, not from the script.
    assert rows[2].blocks[0]["content"] == "4"
    assert rows[1].content == "[called calc]"
    # The tool_result rides on the user role, as messages.py decided.
    assert rows[2].role == MessageRole.user


async def test_the_second_turn_sees_the_first(db, sid, monkeypatch):
    use(monkeypatch, ProviderResponse(text="one"))
    await service.answer_turn(db, sid, "first")
    p = use(monkeypatch, ProviderResponse(text="two"))
    await service.answer_turn(db, sid, "second")
    assert len(p.calls[0]) == 3          # 2 stored rows + the new question
    assert [r.position for r in
            await service.load_rows(db, sid)] == [0, 1, 2, 3]


async def test_sessions_do_not_leak_into_each_other(db, sid, owner,
                                                    monkeypatch):
    other = Session(user_uuid=owner)
    db.add(other)
    await db.commit()

    use(monkeypatch, ProviderResponse(text="a"))
    await service.answer_turn(db, sid, "mine")
    p = use(monkeypatch, ProviderResponse(text="b"))
    await service.answer_turn(db, other.session_id, "theirs")

    assert len(p.calls[0]) == 1          # the other session saw nothing
    assert len(await service.load_rows(db, sid)) == 2


async def test_a_failed_run_writes_nothing_at_all(db, sid, monkeypatch):
    use(monkeypatch, ProviderResponse(text="ok"))
    await service.answer_turn(db, sid, "first")

    class Boom:
        name = "boom"

        def complete(self, transcript, tools):
            raise RuntimeError("provider down")

    monkeypatch.setattr(service, "get_provider", Boom)
    with pytest.raises(RuntimeError, match="provider down"):
        await service.answer_turn(db, sid, "second")

    rows = await service.load_rows(db, sid)
    assert len(rows) == 2                # the turn left no trace
    assert rows[0].content == "first"


async def test_the_system_prompt_is_not_stored_as_a_row(db, sid, monkeypatch):
    p = use(monkeypatch, ProviderResponse(text="ok"))
    await service.answer_turn(db, sid, "hi")
    assert p.calls[0].system == service.SYSTEM_PROMPT
    assert all(r.role != MessageRole.system
               for r in await service.load_rows(db, sid))


async def test_a_legacy_row_with_empty_blocks_still_loads(db, sid, monkeypatch):
    # Your blocks column is NOT NULL DEFAULT '[]', so pre-migration rows
    # hold [] and the content fallback in mapping.py is what reads them.
    db.add(MessageRow(session_id=sid, role=MessageRole.user,
                      content="asked long ago", blocks=[], position=0))
    await db.commit()
    p = use(monkeypatch, ProviderResponse(text="still here"))
    await service.answer_turn(db, sid, "and now?")
    assert p.calls[0].messages[0].blocks[0].text == "asked long ago"


async def test_the_stored_uuid_survives_a_reload(db, sid, monkeypatch):
    use(monkeypatch, ProviderResponse(text="ok"))
    turn = await service.answer_turn(db, sid, "hi")
    rows = await service.load_rows(db, sid)
    assert str(rows[0].message_id) == str(turn.stored[0].message_id)

# ── list_sessions ────────────────────────────────────────────────────────

async def test_the_list_has_each_conversation_titled_by_its_question(
        db, sid, monkeypatch):
    use(monkeypatch,
        ProviderResponse(tool_calls=(
            ToolCallRef(id="t1", name="calc", args={"expression": "2+2"}),)),
        ProviderResponse(text="It is 4."))
    await service.answer_turn(db, sid, "What is 2+2?\nShow your work.")
    use(monkeypatch, ProviderResponse(text="ok"))
    await service.answer_turn(db, sid, "and 3+3?")

    [listed] = await service.list_sessions(db, await _owner_of(db, sid))
    assert listed.session_id == sid
    # The opening question - not the tool result, which is also role user,
    # and not the later question.
    assert listed.title == "What is 2+2?"
    rows = await service.load_rows(db, sid)
    assert listed.updated_at == max(r.created_at for r in rows)


async def test_the_list_is_newest_first_and_skips_empty_sessions(
        db, sid, owner, monkeypatch):
    older, empty = Session(user_uuid=owner), Session(user_uuid=owner)
    db.add_all([older, empty])
    await db.commit()

    use(monkeypatch, ProviderResponse(text="a"))
    await service.answer_turn(db, older.session_id, "older")
    use(monkeypatch, ProviderResponse(text="b"))
    await service.answer_turn(db, sid, "newer")

    listed = await service.list_sessions(db, owner)
    assert [s.session_id for s in listed] == [sid, older.session_id]


async def test_the_list_shows_only_the_callers_sessions(db, sid, monkeypatch):
    stranger = User(email="stranger@example.com", hashed_password="x")
    db.add(stranger)
    await db.commit()
    theirs = Session(user_uuid=stranger.uuid)
    db.add(theirs)
    await db.commit()

    use(monkeypatch, ProviderResponse(text="a"))
    await service.answer_turn(db, sid, "mine")
    use(monkeypatch, ProviderResponse(text="b"))
    await service.answer_turn(db, theirs.session_id, "theirs")

    assert [s.title for s in await service.list_sessions(db, stranger.uuid)] \
        == ["theirs"]


async def test_legacy_rows_are_titled_by_the_earliest_user_row(db, sid):
    # Pre-position rows all sit at position 0; created_at decides.
    db.add(MessageRow(session_id=sid, role=MessageRole.user,
                      content="asked first", blocks=[], position=0))
    await db.commit()
    db.add(MessageRow(session_id=sid, role=MessageRole.user,
                      content="asked second", blocks=[], position=0))
    await db.commit()
    [listed] = await service.list_sessions(db, await _owner_of(db, sid))
    assert listed.title == "asked first"


async def _owner_of(db, sid):
    return (await db.get(Session, sid)).user_uuid
