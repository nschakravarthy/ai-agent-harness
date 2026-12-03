"""mapping.py — rows in, rows out, no database.

Rows are SimpleNamespace because that is all the mapping needs them to be:
something with attributes. Nothing here imports SQLAlchemy, which is the
property the module exists to have.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from harness.mapping import (
    message_to_row,
    new_messages,
    render_content,
    row_to_message,
    rows_to_transcript,
)
from harness.messages import (
    Message,
    TextBlock,
    ToolCall,
    ToolResult,
    Transcript,
)

AT = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)


def row(role="user", blocks=None, content="", message_id="r1",
        created_at=AT, position=0):
    """A row is anything with the right attributes. SimpleNamespace is one."""
    return SimpleNamespace(message_id=message_id, role=role, blocks=blocks,
                           content=content, created_at=created_at,
                           position=position)


# ── reading one row ──────────────────────────────────────────────────────

def test_a_text_row_becomes_a_text_message():
    m = row_to_message(row(blocks=[{"kind": "text", "text": "hello"}]))
    assert m.role == "user"
    assert m.blocks[0].text == "hello"


def test_a_tool_call_row_round_trips_through_json():
    m = row_to_message(row(role="agent", blocks=[
        {"kind": "tool_call", "id": "t1", "name": "calc",
         "args": {"expression": "2+2"}}]))
    assert m.blocks[0].kind == "tool_call"
    assert m.blocks[0].args == {"expression": "2+2"}


def test_a_tool_result_row_keeps_its_error_flag():
    m = row_to_message(row(blocks=[
        {"kind": "tool_result", "call_id": "t1", "content": "boom",
         "is_error": True}]))
    assert m.blocks[0].is_error is True


def test_a_row_with_several_blocks_keeps_their_order():
    m = row_to_message(row(role="agent", blocks=[
        {"kind": "tool_call", "id": "a", "name": "calc", "args": {}},
        {"kind": "tool_call", "id": "b", "name": "calc", "args": {}}]))
    assert [b.id for b in m.blocks] == ["a", "b"]


def test_a_row_with_no_blocks_falls_back_to_the_content_column():
    # A conversation that predates the blocks column still loads, as the
    # text-only history it actually was.
    m = row_to_message(row(blocks=None, content="legacy text"))
    assert m.blocks[0].kind == "text"
    assert m.blocks[0].text == "legacy text"


def test_an_empty_blocks_list_also_falls_back():
    # [] is falsy, so it takes the same path as NULL. Deliberate: a row with
    # no blocks has nothing to validate either way. This is the real case —
    # the column is NOT NULL DEFAULT '[]'.
    m = row_to_message(row(blocks=[], content="still here"))
    assert m.blocks[0].text == "still here"


def test_the_tables_agent_role_reads_as_assistant():
    # The table's word for the model's turn is "agent".
    assert row_to_message(row(role="agent", content="hi")).role == "assistant"


def test_an_assistant_spelling_also_reads():
    # Rows may exist either way, so both spellings load.
    assert row_to_message(
        row(role="assistant", content="hi")).role == "assistant"


def test_an_unknown_role_is_refused():
    with pytest.raises(ValueError, match="unknown role"):
        row_to_message(row(role="robot", content="hi"))


def test_the_stored_id_and_timestamp_are_kept():
    # A reloaded message is the same message, not a copy with a new identity.
    m = row_to_message(row(message_id="row-42", content="hi"))
    assert m.id == "row-42"
    assert m.created_at == AT


def test_a_uuid_primary_key_becomes_a_string():
    # The column is a UUID; Message.id is a str. str() bridges them, and
    # without it the id would not survive a round trip.
    from uuid import UUID
    key = UUID("0f2b9c7e-1d4a-4c8e-9f33-2b6d5a1c7e88")
    assert row_to_message(row(message_id=key, content="hi")).id == str(key)


def test_an_enum_role_column_is_unwrapped():
    # role is declared as a str-backed enum, so the ORM hands back the
    # member, not the string. Member names are irrelevant; values are read.
    from enum import Enum

    class MessageRole(str, Enum):
        agent = "agent"

    m = row_to_message(row(role=MessageRole.agent, content="hi"))
    assert m.role == "assistant"


def test_a_row_without_a_primary_key_gets_a_generated_id():
    m = row_to_message(SimpleNamespace(role="user", content="hi"))
    assert m.id          # a uuid from the default_factory
    assert m.blocks[0].text == "hi"


def test_a_bad_block_shape_fails_loudly():
    with pytest.raises(Exception):
        row_to_message(row(blocks=[{"kind": "text"}]))     # no text key


# ── reading the whole conversation ───────────────────────────────────────

def test_rows_become_a_transcript_in_the_order_given():
    t = rows_to_transcript([row(message_id="1", content="one"),
                            row(message_id="2", role="agent",
                                content="two")])
    assert [m.blocks[0].text for m in t.messages] == ["one", "two"]


def test_the_system_prompt_is_passed_in_not_stored():
    # It lives in config, not in the messages table.
    t = rows_to_transcript([row(content="hi")], system="Be concise.")
    assert t.system == "Be concise."


def test_no_rows_gives_an_empty_transcript():
    assert len(rows_to_transcript([])) == 0


# ── render_content ───────────────────────────────────────────────────────

def test_text_renders_as_itself():
    assert render_content([TextBlock(text="hello")]) == "hello"


def test_a_tool_call_renders_as_a_readable_marker():
    assert render_content([
        ToolCall(id="t1", name="calc", args={"expression": "2+2"})
    ]) == "[called calc]"


def test_a_tool_result_renders_its_output():
    assert render_content([
        ToolResult(call_id="t1", content="4")]) == "[returned: 4]"


def test_a_failed_result_says_so():
    out = render_content([
        ToolResult(call_id="t1", content="no such tool", is_error=True)])
    assert out == "[failed: no such tool]"


def test_a_long_result_is_truncated():
    out = render_content([ToolResult(call_id="t1", content="x" * 500)])
    assert len(out) < 250


def test_several_blocks_render_on_separate_lines():
    out = render_content([TextBlock(text="thinking"),
                          ToolCall(id="t1", name="calc", args={})])
    assert out == "thinking\n[called calc]"


def test_no_blocks_renders_as_an_empty_string():
    assert render_content([]) == ""


# ── writing one row ──────────────────────────────────────────────────────

def test_a_row_carries_every_column_the_table_needs():
    m = Message.user_text("hello")
    r = message_to_row(m, session_id="s1", position=7)
    assert set(r) == {"message_id", "session_id", "role", "content", "blocks",
                      "position", "created_at"}
    assert r["session_id"] == "s1"
    assert r["position"] == 7
    assert r["message_id"] == m.id


def test_the_blocks_column_is_json_safe():
    # mode="json" matters: a raw model_dump puts datetime objects inside the
    # JSONB value and the insert fails at the driver.
    r = message_to_row(Message.user_text("hi"), "s1", 0)
    assert r["blocks"] == [{"kind": "text", "text": "hi"}]


def test_an_assistant_message_is_written_as_the_tables_agent_role():
    # MessageRole has no "assistant" member, so emitting that string would
    # raise ValueError the moment the service builds the enum.
    r = message_to_row(Message.assistant_text("hi"), "s1", 0)
    assert r["role"] == "agent"


def test_a_user_message_keeps_its_role():
    assert message_to_row(Message.user_text("hi"), "s1", 0)["role"] == "user"


def test_the_content_column_is_filled_for_anything_reading_only_text():
    r = message_to_row(
        Message.assistant_tool_call(ToolCall(id="t1", name="calc", args={})),
        "s1", 0)
    assert r["content"] == "[called calc]"


def test_a_row_round_trips_back_to_an_equal_message():
    # Through "agent" and back to "assistant" without losing anything.
    original = Message.assistant_tool_call(
        ToolCall(id="t1", name="calc", args={"expression": "2+2"}))
    reloaded = row_to_message(SimpleNamespace(
        **message_to_row(original, "s1", 0)))
    assert reloaded == original


# ── new_messages ─────────────────────────────────────────────────────────

def test_only_the_messages_a_run_added_come_back():
    t = Transcript(messages=[Message.user_text("old"),
                             Message.assistant_text("older")])
    t.append(Message.user_text("new"))
    assert [m.blocks[0].text for m in new_messages(t, 2)] == ["new"]


def test_a_run_that_added_nothing_gives_an_empty_list():
    t = Transcript(messages=[Message.user_text("old")])
    assert new_messages(t, 1) == []


def test_a_fresh_conversation_writes_everything():
    t = Transcript(messages=[Message.user_text("hi"),
                             Message.assistant_text("hello")])
    assert len(new_messages(t, 0)) == 2


def test_a_shrunken_transcript_is_refused_rather_than_silently_wrong():
    # Guards the bug where the service replaces the transcript instead of
    # appending: the slice would quietly return [] and the turn vanishes.
    t = Transcript(messages=[Message.user_text("only one")])
    with pytest.raises(ValueError, match="exceeds transcript length"):
        new_messages(t, 5)


def test_positions_follow_on_from_what_was_already_stored():
    # How the service numbers the rows it is about to insert.
    t = Transcript(messages=[Message.user_text("old")])
    t.append(Message.user_text("q"))
    t.append(Message.assistant_text("a"))

    already = 1
    rows = [message_to_row(m, "s1", already + i)
            for i, m in enumerate(new_messages(t, already))]
    assert [r["position"] for r in rows] == [1, 2]