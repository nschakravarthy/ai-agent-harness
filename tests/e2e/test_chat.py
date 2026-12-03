from __future__ import annotations

import uuid as uuid_pkg

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession as SQLModelSession

from harness.providers.base import ProviderResponse, ToolCallRef
from harness.providers.mock import MockProvider
from harness.tools.registry import ToolRegistry
from harness.tools.std import calc

from api.conversation import service
from api.conversation.models import Session
from api.core import middleware
from api.core.db import get_async_session
from api.main import app
from api.user.models import User
from api.user.utils import create_token_session_id


def _auth(user_uuid) -> dict[str, str]:
    """A real access token, so the real AuthMiddleware runs and passes."""
    token = create_token_session_id({"user_id": str(user_uuid)})["access_token"]
    return {"Authorization": f"Token {token}"}


@pytest.fixture
async def ctx(pg_url, monkeypatch):
    engine = create_async_engine(pg_url)
    async with engine.begin() as c:
        await c.run_sync(SQLModel.metadata.drop_all)
        await c.run_sync(SQLModel.metadata.create_all)
    maker = sessionmaker(engine, class_=SQLModelSession,
                         expire_on_commit=False)
    async with maker() as db:
        user = User(email=f"{uuid_pkg.uuid4()}@example.com", hashed_password="x")
        db.add(user)
        await db.commit()
        session = Session(user_uuid=user.uuid)
        db.add(session)
        await db.commit()

        # Only the database is swapped: the routes get the test session, and
        # the auth middleware, which opens its own sessions to look the user
        # up, gets a factory bound to the test engine.
        app.dependency_overrides[get_async_session] = lambda: db
        monkeypatch.setattr(middleware, "AsyncSessionLocal",
                            async_sessionmaker(engine, expire_on_commit=False))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test",
                               headers=_auth(user.uuid)) as client:
            yield client, db, user, session
        app.dependency_overrides.clear()
    await engine.dispose()


def use(monkeypatch, *responses):
    p = MockProvider(list(responses))
    monkeypatch.setattr(service, "get_provider", lambda: p)
    monkeypatch.setattr(service, "get_registry",
                        lambda: ToolRegistry(tools=[calc]))
    return p


def hdr(session):
    return {"x-session-id": str(session.session_id)}


async def test_one_post_returns_the_whole_turn(ctx, monkeypatch):
    client, _, _, session = ctx
    use(monkeypatch, ProviderResponse(text="hello back"))

    r = await client.post("/api/v1/conversation/chat", json={"message": "hello"},
                          headers=hdr(session))

    assert r.status_code == 200
    body = r.json()
    assert body["session_id"] == str(session.session_id)
    assert body["reply"] == "hello back"
    assert [(m["role"], m["kind"], m["content"]) for m in body["messages"]] == [
        ("user", "text", "hello"), ("agent", "text", "hello back")]


async def test_a_tool_turn_comes_back_with_its_kinds(ctx, monkeypatch):
    client, _, _, session = ctx
    use(monkeypatch,
        ProviderResponse(tool_calls=(
            ToolCallRef(id="t1", name="calc", args={"expression": "2+2"}),)),
        ProviderResponse(text="It is 4."))

    r = await client.post("/api/v1/conversation/chat", json={"message": "2+2?"},
                          headers=hdr(session))

    body = r.json()
    assert body["reply"] == "It is 4."
    assert [m["kind"] for m in body["messages"]] == [
        "text", "tool_call", "tool_result", "text"]
    tool_result = body["messages"][2]
    assert tool_result["role"] == "user"
    assert tool_result["kind"] == "tool_result"
    assert tool_result["content"] == "[returned: 4]"


async def test_two_posts_build_one_conversation(ctx, monkeypatch):
    client, db, _, session = ctx
    use(monkeypatch, ProviderResponse(text="one"))
    await client.post("/api/v1/conversation/chat", json={"message": "first"},
                      headers=hdr(session))
    use(monkeypatch, ProviderResponse(text="two"))
    r = await client.post("/api/v1/conversation/chat", json={"message": "second"},
                          headers=hdr(session))

    assert [m["position"] for m in r.json()["messages"]] == [2, 3]
    assert len(await service.load_rows(db, session.session_id)) == 4


async def test_another_users_session_is_a_404(ctx, monkeypatch):
    client, db, _, _ = ctx
    stranger = User(email=f"{uuid_pkg.uuid4()}@example.com", hashed_password="x")
    db.add(stranger)
    await db.commit()
    theirs = Session(user_uuid=stranger.uuid)
    db.add(theirs)
    await db.commit()

    p = use(monkeypatch, ProviderResponse(text="should not run"))
    r = await client.post("/api/v1/conversation/chat", json={"message": "peek"},
                          headers=hdr(theirs))
    assert r.status_code == 404
    assert p.calls == []


async def test_an_unknown_session_is_a_404(ctx, monkeypatch):
    client, _, _, _ = ctx
    use(monkeypatch, ProviderResponse(text="should not run"))
    r = await client.post(
        "/api/v1/conversation/chat", json={"message": "hello"},
        headers={"x-session-id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404


async def test_a_malformed_header_is_a_400(ctx, monkeypatch):
    client, _, _, _ = ctx
    use(monkeypatch, ProviderResponse(text="should not run"))
    r = await client.post("/api/v1/conversation/chat", json={"message": "hi"},
                          headers={"x-session-id": "not-a-uuid"})
    assert r.status_code == 400


async def test_a_missing_header_is_a_422(ctx, monkeypatch):
    client, _, _, _ = ctx
    use(monkeypatch, ProviderResponse(text="should not run"))
    r = await client.post("/api/v1/conversation/chat", json={"message": "hi"})
    assert r.status_code == 422


async def test_an_empty_message_is_rejected_before_any_model_call(ctx, monkeypatch):
    client, _, _, session = ctx
    p = use(monkeypatch, ProviderResponse(text="should not run"))
    r = await client.post("/api/v1/conversation/chat", json={"message": ""},
                          headers=hdr(session))
    assert r.status_code == 422
    assert p.calls == []


async def test_an_unknown_field_is_rejected(ctx, monkeypatch):
    client, _, _, session = ctx
    use(monkeypatch, ProviderResponse(text="x"))
    r = await client.post("/api/v1/conversation/chat",
                          json={"message": "hi", "temperature": 0.9},
                          headers=hdr(session))
    assert r.status_code == 422


async def test_a_provider_failure_is_a_502_and_writes_nothing(ctx, monkeypatch):
    client, db, _, session = ctx

    class Boom:
        name = "boom"
        def complete(self, transcript, tools):
            raise RuntimeError("provider down")

    monkeypatch.setattr(service, "get_provider", Boom)
    monkeypatch.setattr(service, "get_registry",
                        lambda: ToolRegistry(tools=[calc]))

    r = await client.post("/api/v1/conversation/chat", json={"message": "hello"},
                          headers=hdr(session))

    assert r.status_code == 502
    assert await service.load_rows(db, session.session_id) == []


async def test_the_session_still_works_after_a_failed_turn(ctx, monkeypatch):
    # The rollback in the route is what makes this pass.
    client, db, _, session = ctx

    class Boom:
        name = "boom"
        def complete(self, transcript, tools):
            raise RuntimeError("provider down")

    monkeypatch.setattr(service, "get_provider", Boom)
    monkeypatch.setattr(service, "get_registry",
                        lambda: ToolRegistry(tools=[calc]))
    await client.post("/api/v1/conversation/chat", json={"message": "doomed"},
                      headers=hdr(session))

    use(monkeypatch, ProviderResponse(text="recovered"))
    r = await client.post("/api/v1/conversation/chat", json={"message": "again"},
                          headers=hdr(session))
    assert r.status_code == 200
    assert r.json()["reply"] == "recovered"
    assert [m["position"] for m in r.json()["messages"]] == [0, 1]


async def test_the_session_endpoint_still_works(ctx):
    client, _, _, _ = ctx
    r = await client.post("/api/v1/conversation/session")
    assert r.status_code == 200
    assert uuid_pkg.UUID(r.json()["session_id"])

# ── the conversation list and its history ────────────────────────────────

async def test_the_list_has_the_conversation_once_it_has_messages(
        ctx, monkeypatch):
    client, _, _, session = ctx
    r = await client.get("/api/v1/conversation/sessions")
    assert r.status_code == 200
    assert r.json() == []                # created, but nothing said yet

    use(monkeypatch, ProviderResponse(text="hello back"))
    await client.post("/api/v1/conversation/chat", json={"message": "hello"},
                      headers=hdr(session))

    r = await client.get("/api/v1/conversation/sessions")
    [listed] = r.json()
    assert listed["session_id"] == str(session.session_id)
    assert listed["title"] == "hello"
    assert set(listed) == {"session_id", "title", "created_at", "updated_at"}


async def test_the_history_returns_every_row_with_its_kind(ctx, monkeypatch):
    client, _, _, session = ctx
    use(monkeypatch,
        ProviderResponse(tool_calls=(
            ToolCallRef(id="t1", name="calc", args={"expression": "2+2"}),)),
        ProviderResponse(text="It is 4."))
    posted = await client.post("/api/v1/conversation/chat",
                               json={"message": "2+2?"}, headers=hdr(session))

    r = await client.get(
        f"/api/v1/conversation/sessions/{session.session_id}/messages")
    assert r.status_code == 200
    assert [(m["role"], m["kind"]) for m in r.json()] == [
        ("user", "text"), ("agent", "tool_call"),
        ("user", "tool_result"), ("agent", "text")]
    # The same rows the chat response handed back.
    assert r.json() == posted.json()["messages"]


async def test_another_users_history_is_a_404(ctx, monkeypatch):
    client, db, _, _ = ctx
    stranger = User(email=f"{uuid_pkg.uuid4()}@example.com", hashed_password="x")
    db.add(stranger)
    await db.commit()
    theirs = Session(user_uuid=stranger.uuid)
    db.add(theirs)
    await db.commit()

    r = await client.get(
        f"/api/v1/conversation/sessions/{theirs.session_id}/messages")
    assert r.status_code == 404
    assert (await client.get("/api/v1/conversation/sessions")).json() == []


async def test_a_malformed_history_id_is_a_422(ctx):
    client, _, _, _ = ctx
    r = await client.get("/api/v1/conversation/sessions/not-a-uuid/messages")
    assert r.status_code == 422
