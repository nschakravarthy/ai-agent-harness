"""The streaming endpoint over HTTP: framing, headers, error frames, storage.

The real app, behind its real auth middleware, against the tests' own
database — set up as in test_chat.py. Only the provider and the registry
are swapped, at the names the route looks them up by.

ASGITransport for the frame-level assertions, and one real uvicorn socket
for the disconnect, which ASGITransport cannot report.
"""
from __future__ import annotations

import asyncio
import json
import socket
import uuid as uuid_pkg

import httpx
import pytest
import uvicorn
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession as SQLModelSession

from api.conversation import routes, service
from api.conversation.models import Session
from api.core import middleware
from api.core.db import get_async_session
from api.main import app
from api.user.models import User
from api.user.utils import create_token_session_id
from harness.providers.base import ProviderResponse, ToolCallRef
from harness.tools.registry import ToolRegistry
from harness.tools.std import calc
from tests.fakes import Boom, Hanger, SlowMock

STREAM = "/api/v1/conversation/chat/stream"


def parse(text: str) -> list[dict]:
    """SSE frames out of a response body."""
    out = []
    for block in text.split("\n\n"):
        block = block.strip()
        if block.startswith("data: "):
            out.append(json.loads(block[6:]))
    return out


def _auth(user_uuid) -> dict[str, str]:
    """A real access token, so the real AuthMiddleware runs and passes."""
    token = create_token_session_id({"user_id": str(user_uuid)})["access_token"]
    return {"Authorization": f"Token {token}"}


@pytest.fixture
async def ctx(pg_url, monkeypatch):
    """(db, user, session), with the app pointed at the test database."""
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

        app.dependency_overrides[get_async_session] = lambda: db
        monkeypatch.setattr(middleware, "AsyncSessionLocal",
                            async_sessionmaker(engine, expire_on_commit=False))
        monkeypatch.setattr(routes, "get_registry",
                            lambda: ToolRegistry(tools=[calc]))
        yield db, user, session
        app.dependency_overrides.clear()
    await engine.dispose()


@pytest.fixture
async def client(ctx):
    _, user, session = ctx
    async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test",
            headers={**_auth(user.uuid),
                     "x-session-id": str(session.session_id)}) as c:
        yield c


def use(monkeypatch, provider):
    monkeypatch.setattr(routes, "get_async_provider", lambda: provider)
    return provider


async def test_text_arrives_as_several_frames(client, monkeypatch):
    use(monkeypatch, SlowMock([ProviderResponse(text="twenty one")]))
    r = await client.post(STREAM, json={"message": "x"})

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    frames = parse(r.text)
    texts = [f for f in frames if f["type"] == "text"]
    assert len(texts) > 1                                  # streamed
    assert "".join(f["text"] for f in texts) == "twenty one"
    assert frames[-1] == {"type": "done", "reply": "twenty one"}


async def test_a_tool_turn_sends_start_and_end_frames(client, monkeypatch):
    use(monkeypatch, SlowMock([
        ProviderResponse(tool_calls=(ToolCallRef(id="t1", name="calc",
                                                 args={"expression": "2*9"}),)),
        ProviderResponse(text="18")]))
    frames = parse((await client.post(STREAM, json={"message": "2*9?"})).text)

    kinds = [f["type"] for f in frames]
    assert kinds.index("tool_start") < kinds.index("tool_end")
    assert frames[-1]["reply"] == "18"


async def test_frames_are_delimited_by_a_blank_line(client, monkeypatch):
    # Without the second newline the browser buffers each frame waiting for
    # its end, and nothing appears until the next one arrives.
    use(monkeypatch, SlowMock([ProviderResponse(text="abcdefgh")]))
    body = (await client.post(STREAM, json={"message": "x"})).text

    assert body.startswith("data: ")
    assert body.count("\n\n") >= 2


async def test_the_proxy_buffering_header_is_set(client, monkeypatch):
    # Missing, streaming works locally and silently buffers behind nginx.
    use(monkeypatch, SlowMock([ProviderResponse(text="hi")]))
    r = await client.post(STREAM, json={"message": "x"})

    assert r.headers["x-accel-buffering"] == "no"
    assert r.headers["cache-control"] == "no-cache"


# ── what gets stored ─────────────────────────────────────────────────────

async def test_done_means_the_turn_is_stored(ctx, client, monkeypatch):
    db, _, session = ctx
    use(monkeypatch, SlowMock([
        ProviderResponse(tool_calls=(ToolCallRef(id="t1", name="calc",
                                                 args={"expression": "2+2"}),)),
        ProviderResponse(text="It is 4.")]))
    frames = parse((await client.post(STREAM, json={"message": "2+2?"})).text)
    assert frames[-1]["type"] == "done"

    rows = await service.load_rows(db, session.session_id)
    assert [r.position for r in rows] == [0, 1, 2, 3]
    assert [r.blocks[0]["kind"] for r in rows] == [
        "text", "tool_call", "tool_result", "text"]
    assert rows[-1].content == "It is 4."


async def test_a_second_turn_carries_on_the_positions(ctx, client, monkeypatch):
    db, _, session = ctx
    use(monkeypatch, SlowMock([ProviderResponse(text="one")]))
    await client.post(STREAM, json={"message": "first"})
    use(monkeypatch, SlowMock([ProviderResponse(text="two")]))
    await client.post(STREAM, json={"message": "second"})

    rows = await service.load_rows(db, session.session_id)
    assert [(r.position, r.content) for r in rows] == [
        (0, "first"), (1, "one"), (2, "second"), (3, "two")]


async def test_a_failing_run_sends_an_error_frame_and_writes_nothing(
        ctx, client, monkeypatch):
    # Status 200: the headers went out with the first frame, so there is no
    # status code left to change. Every later failure is content.
    db, _, session = ctx
    use(monkeypatch, Boom())
    r = await client.post(STREAM, json={"message": "x"})

    assert r.status_code == 200
    frames = parse(r.text)
    assert frames[-1]["type"] == "error"
    assert all(f["type"] != "done" for f in frames)
    assert await service.load_rows(db, session.session_id) == []


# ── refused before the stream starts: ordinary status codes ──────────────

async def test_an_unknown_session_is_a_404(client, monkeypatch):
    use(monkeypatch, Boom("should not run"))
    r = await client.post(
        STREAM, json={"message": "x"},
        headers={"x-session-id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404


async def test_another_users_session_is_a_404(ctx, client, monkeypatch):
    db, _, _ = ctx
    stranger = User(email=f"{uuid_pkg.uuid4()}@example.com", hashed_password="x")
    db.add(stranger)
    await db.commit()
    theirs = Session(user_uuid=stranger.uuid)
    db.add(theirs)
    await db.commit()

    use(monkeypatch, Boom("should not run"))
    r = await client.post(STREAM, json={"message": "peek"},
                          headers={"x-session-id": str(theirs.session_id)})
    assert r.status_code == 404


async def test_a_malformed_header_is_a_400(client, monkeypatch):
    use(monkeypatch, Boom("should not run"))
    r = await client.post(STREAM, json={"message": "x"},
                          headers={"x-session-id": "not-a-uuid"})
    assert r.status_code == 400


async def test_no_token_is_a_401(ctx, monkeypatch):
    _, _, session = ctx
    use(monkeypatch, Boom("should not run"))
    async with AsyncClient(transport=ASGITransport(app=app),
                           base_url="http://test") as c:
        r = await c.post(STREAM, json={"message": "x"},
                         headers={"x-session-id": str(session.session_id)})
    assert r.status_code == 401


# ── the disconnect, on a real socket ─────────────────────────────────────

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
async def server(ctx):
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="error"))
    task = asyncio.create_task(srv.serve())
    for _ in range(100):
        if srv.started:
            break
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    await asyncio.wait_for(task, timeout=5)


async def test_a_real_disconnect_cancels_the_run_and_writes_nothing(
        ctx, server, monkeypatch):
    db, user, session = ctx
    hanger = use(monkeypatch, Hanger())

    async with httpx.AsyncClient(
            headers={**_auth(user.uuid),
                     "x-session-id": str(session.session_id)}) as c:
        async with c.stream("POST", f"{server}{STREAM}",
                            json={"message": "x"}) as r:
            assert r.status_code == 200
            async for line in r.aiter_lines():
                if line.startswith("data: "):
                    break                  # one frame, then walk away

    # The run was mid-sleep. Uncancelled, this would need 30 seconds.
    for _ in range(40):
        if hanger.closed:
            break
        await asyncio.sleep(0.05)
    assert hanger.closed
    assert await service.load_rows(db, session.session_id) == []
