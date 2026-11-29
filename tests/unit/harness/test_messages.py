"""messages.py — the shape of a conversation."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from harness.messages import (
    Message,
    TextBlock,
    ToolCall,
    ToolResult,
    Transcript,
)


# ── blocks ───────────────────────────────────────────────────────────────

def test_a_block_cannot_be_edited_once_made():
    # A block is a historical fact: the model said what it said.
    with pytest.raises(ValidationError):
        TextBlock(text="hi").text = "bye"


def test_a_block_rejects_a_field_it_does_not_have():
    # Blocks get built from provider responses, so a typo must fail where it
    # happens rather than show up later as a missing value.
    with pytest.raises(ValidationError):
        TextBlock(text="hi", txet="typo")


def test_each_block_carries_its_own_tag():
    assert TextBlock(text="hi").kind == "text"
    assert ToolCall(id="c1", name="calc", args={}).kind == "tool_call"
    assert ToolResult(call_id="c1", content="4").kind == "tool_result"


def test_a_tool_result_is_not_an_error_by_default():
    assert ToolResult(call_id="c1", content="4").is_error is False


# ── Message ──────────────────────────────────────────────────────────────

def test_a_message_rejects_a_role_that_is_not_one_of_the_three():
    with pytest.raises(ValidationError):
        Message(role="robot", blocks=[])


def test_every_message_gets_its_own_id_and_timestamp():
    a, b = Message.user_text("hi"), Message.user_text("hi")
    assert a.id != b.id
    assert a.created_at is not None


def test_user_text_makes_a_user_message_holding_one_text_block():
    m = Message.user_text("What is 2 + 2?")
    assert m.role == "user"
    assert m.blocks == [TextBlock(text="What is 2 + 2?")]


def test_a_tool_result_rides_on_the_user_role():
    # Semantically a tool result; transport-wise what Anthropic wants. The
    # block type carries the meaning, the role carries the convention.
    m = Message.tool_result(ToolResult(call_id="c1", content="4"))
    assert m.role == "user"
    assert m.blocks[0].kind == "tool_result"


def test_a_tool_call_is_recorded_as_an_assistant_turn():
    m = Message.assistant_tool_call(
        ToolCall(id="c1", name="calc", args={"expression": "2 + 2"}))
    assert m.role == "assistant"
    assert m.blocks[0].name == "calc"


# ── Transcript ───────────────────────────────────────────────────────────

def test_a_transcript_starts_empty():
    t = Transcript()
    assert len(t) == 0
    assert t.last() is None


def test_the_system_prompt_lives_outside_the_message_list():
    # Anthropic takes it as a top-level `system` parameter and OpenAI as
    # `instructions`, so storing it as messages[0] would mean every adapter
    # having to find and strip it.
    t = Transcript(system="Be concise.")
    assert t.system == "Be concise."
    assert len(t) == 0


def test_messages_keep_the_order_they_were_appended_in():
    t = Transcript()
    t.append(Message.user_text("first"))
    t.append(Message.assistant_text("second"))
    assert [b.text for m in t.messages for b in m.blocks] == ["first", "second"]
    assert t.last().role == "assistant"


def test_a_transcript_holds_the_message_objects_it_was_given():
    # Pydantic passes existing model instances through rather than copying,
    # so the loop can append and the caller sees it.
    t, m = Transcript(), Message.user_text("hi")
    t.append(m)
    assert t.messages[0] is m


# ── the round trip that persistence depends on ───────────────────────────

def test_a_conversation_survives_json_and_comes_back_typed():
    original = Transcript(system="Be concise.")
    original.append(Message.user_text("What is 2 + 2?"))
    original.append(Message.assistant_tool_call(
        ToolCall(id="c1", name="calc", args={"expression": "2 + 2"})))
    original.append(Message.tool_result(ToolResult(call_id="c1", content="4")))
    original.append(Message.assistant_text("2 + 2 is 4."))

    back = Transcript.model_validate(original.model_dump(mode="json"))

    # The tag is what lets Pydantic rebuild the right class rather than
    # guessing from the shape.
    assert type(back.messages[1].blocks[0]) is ToolCall
    assert type(back.messages[2].blocks[0]) is ToolResult
    # The id tying a result to its call has to survive, or a replayed turn
    # is rejected by the provider.
    assert back.messages[1].blocks[0].id == back.messages[2].blocks[0].call_id


def test_an_unknown_block_tag_is_rejected_on_the_way_back_in():
    raw = {"messages": [{"role": "user", "blocks": [{"kind": "nope"}]}]}
    with pytest.raises(ValidationError):
        Transcript.model_validate(raw)