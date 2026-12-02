"""The Anthropic adapter, both directions, with no network and no key.

Outbound is pure translation. Inbound reads whatever has `.type`, so a
SimpleNamespace stands in for an SDK object — and `complete` takes an
injected client, so the whole provider is testable offline.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from harness.messages import (
    Message,
    TextBlock,
    ToolCall,
    ToolResult,
    Transcript,
)
from harness.providers.anthropic import (
    AnthropicProvider,
    _block_to_anthropic,
    _from_anthropic,
    _to_anthropic,
)


# ── fakes standing in for the SDK ────────────────────────────────────────

def text(s: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=s)


def tool_use(id: str, name: str, input: dict) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


def reply(*blocks: SimpleNamespace, input_tokens: int = 0,
          output_tokens: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        content=list(blocks),
        usage=SimpleNamespace(input_tokens=input_tokens,
                              output_tokens=output_tokens),
    )


class FakeClient:
    """Records the request and returns a scripted reply."""

    def __init__(self, *replies: SimpleNamespace) -> None:
        self._replies = list(replies) or [reply(text("ok"))]
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs: object) -> SimpleNamespace:
        self.requests.append(kwargs)
        return self._replies.pop(0)


# ── outbound: one block at a time ────────────────────────────────────────

def test_a_text_block_translates():
    assert _block_to_anthropic(TextBlock(text="hi")) == {
        "type": "text", "text": "hi"}


def test_a_tool_call_becomes_tool_use_with_input():
    # Their name for it, and the arguments move under "input".
    assert _block_to_anthropic(
        ToolCall(id="t1", name="calc", args={"expression": "2+2"})) == {
        "type": "tool_use", "id": "t1", "name": "calc",
        "input": {"expression": "2+2"}}


def test_a_tool_result_becomes_tool_result_with_tool_use_id():
    assert _block_to_anthropic(
        ToolResult(call_id="t1", content="4")) == {
        "type": "tool_result", "tool_use_id": "t1",
        "content": "4", "is_error": False}


def test_an_error_result_keeps_its_flag():
    block = ToolResult(call_id="t1", content="boom", is_error=True)
    assert _block_to_anthropic(block)["is_error"] is True


# ── outbound: the whole transcript ───────────────────────────────────────

def test_an_ordinary_exchange_keeps_its_shape():
    t = Transcript()
    t.append(Message.user_text("2+2?"))
    t.append(Message.assistant_tool_call(
        ToolCall(id="t1", name="calc", args={"expression": "2+2"})))
    t.append(Message.tool_result(ToolResult(call_id="t1", content="4")))

    out = _to_anthropic(t)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert out[2]["content"][0]["tool_use_id"] == "t1"


def test_consecutive_same_role_messages_are_merged():
    # Two tool calls in a turn give us two separate result messages. Sent
    # as-is that is two user messages in a row and the API rejects the lot.
    t = Transcript()
    t.append(Message.user_text("do both"))
    t.append(Message(role="assistant", blocks=[
        ToolCall(id="a", name="calc", args={"expression": "1+1"}),
        ToolCall(id="b", name="calc", args={"expression": "2+2"})]))
    t.append(Message.tool_result(ToolResult(call_id="a", content="2")))
    t.append(Message.tool_result(ToolResult(call_id="b", content="4")))

    out = _to_anthropic(t)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    # Both results in one user message, in order, matching both tool_use ids.
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["a", "b"]


def test_roles_always_alternate_after_translation():
    # The property the merge exists to guarantee, asserted directly.
    t = Transcript()
    for _ in range(3):
        t.append(Message.user_text("x"))
        t.append(Message.assistant_text("y"))
        t.append(Message.user_text("z"))
    roles = [m["role"] for m in _to_anthropic(t)]
    assert all(a != b for a, b in zip(roles, roles[1:]))


def test_an_empty_transcript_gives_an_empty_list():
    assert _to_anthropic(Transcript()) == []


def test_a_system_role_message_is_refused_rather_than_dropped():
    t = Transcript()
    t.append(Message(role="system", blocks=[TextBlock(text="Be nice.")]))
    with pytest.raises(ValueError, match="Transcript.system"):
        _to_anthropic(t)


# ── inbound: the reply ───────────────────────────────────────────────────

def test_a_text_reply_becomes_a_final_response():
    r = _from_anthropic(reply(text("hello")))
    assert r.text == "hello"
    assert r.is_final and not r.is_tool_call


def test_several_text_blocks_are_joined():
    assert _from_anthropic(reply(text("one "), text("two"))).text == "one two"


def test_a_tool_use_reply_becomes_a_tool_call():
    r = _from_anthropic(reply(tool_use("t1", "calc", {"expression": "2+2"})))
    assert r.is_tool_call and not r.is_final
    assert r.tool_calls[0].name == "calc"
    assert r.tool_calls[0].args == {"expression": "2+2"}


def test_two_tool_uses_arrive_in_order():
    r = _from_anthropic(reply(tool_use("a", "calc", {}),
                              tool_use("b", "calc", {})))
    assert [c.id for c in r.tool_calls] == ["a", "b"]


def test_no_content_at_all_is_not_a_final_answer():
    # text stays None rather than "", or is_final would call this an answer.
    r = _from_anthropic(reply())
    assert r.text is None
    assert not r.is_final and not r.is_tool_call


def test_text_alongside_a_tool_use_is_not_final():
    # The model often narrates before calling. Both are carried, and
    # is_final is False because the call still has to run. Note that
    # Message.from_assistant_response then keeps the call and drops the
    # narration — a deliberate simplification, pinned here so it is not a
    # surprise later.
    r = _from_anthropic(reply(text("Let me work that out."),
                              tool_use("t1", "calc", {})))
    assert r.text == "Let me work that out."
    assert r.is_tool_call and not r.is_final
    assert Message.from_assistant_response(r).blocks[0].kind == "tool_call"


def test_token_counts_are_carried():
    r = _from_anthropic(reply(text("hi"), input_tokens=12, output_tokens=3))
    assert (r.input_tokens, r.output_tokens) == (12, 3)


def test_a_reply_with_no_usage_does_not_crash():
    r = _from_anthropic(SimpleNamespace(content=[text("hi")]))
    assert r.input_tokens == 0


def test_an_unknown_block_type_is_skipped_not_fatal():
    # A future SDK block type should not take the run down with it.
    r = _from_anthropic(reply(SimpleNamespace(type="thinking", thinking="..."),
                              text("done")))
    assert r.text == "done"


# ── the provider, with an injected client ────────────────────────────────

def provider(*replies: SimpleNamespace) -> tuple[AnthropicProvider,
                                                 FakeClient]:
    client = FakeClient(*replies)
    return AnthropicProvider(client=client, model="test-model"), client


def test_complete_sends_model_max_tokens_and_messages():
    p, client = provider(reply(text("ok")))
    p.complete(Transcript(messages=[Message.user_text("hi")]), [])

    sent = client.requests[0]
    assert sent["model"] == "test-model"
    assert sent["max_tokens"] == 4096
    assert sent["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": "hi"}]}]


def test_the_system_prompt_is_sent_as_its_own_parameter():
    p, client = provider(reply(text("ok")))
    p.complete(Transcript(messages=[Message.user_text("hi")],
                          system="Be concise."), [])
    assert client.requests[0]["system"] == "Be concise."


def test_no_system_prompt_means_no_system_key():
    p, client = provider(reply(text("ok")))
    p.complete(Transcript(messages=[Message.user_text("hi")]), [])
    assert "system" not in client.requests[0]


def test_tool_schemas_are_passed_straight_through():
    p, client = provider(reply(text("ok")))
    schemas = [{"name": "calc", "description": "math",
                "input_schema": {"type": "object"}}]
    p.complete(Transcript(messages=[Message.user_text("hi")]), schemas)
    assert client.requests[0]["tools"] == schemas


def test_an_empty_tool_list_is_omitted_entirely():
    p, client = provider(reply(text("ok")))
    p.complete(Transcript(messages=[Message.user_text("hi")]), [])
    assert "tools" not in client.requests[0]


def test_complete_returns_a_provider_response():
    p, _ = provider(reply(text("the answer"), input_tokens=5))
    r = p.complete(Transcript(messages=[Message.user_text("hi")]), [])
    assert r.text == "the answer" and r.input_tokens == 5


def test_the_provider_satisfies_the_protocol():
    from harness.providers.base import Provider

    p, _ = provider()
    checked: Provider = p          # mypy enforces the shape; this pins name
    assert checked.name == "anthropic"