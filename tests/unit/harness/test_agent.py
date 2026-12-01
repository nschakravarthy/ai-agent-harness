"""agent.py — the loop, in isolation."""
from __future__ import annotations

import pytest

from harness.agent import MAX_ITERATIONS, run
from harness.messages import Message, Transcript
from harness.providers.base import ProviderResponse, ToolCallRef
from harness.providers.mock import MockProvider
from harness.tools.decorator import tool
from harness.tools.registry import ToolRegistry


@tool(side_effects={"read"})
def echo(text: str) -> str:
    """Return the text unchanged."""
    return text


def registry() -> ToolRegistry:
    return ToolRegistry(tools=[echo])


def call(name: str = "echo", call_id: str = "c1", **args: object
         ) -> ProviderResponse:
    return ProviderResponse(tool_calls=(
        ToolCallRef(id=call_id, name=name, args=dict(args)),))


# ── the two branches ─────────────────────────────────────────────────────

def test_a_final_answer_is_returned_straight_away():
    p = MockProvider([ProviderResponse(text="done")])
    assert run(provider=p, registry=registry(), user_message="hi") == "done"
    assert len(p.calls) == 1


def test_a_tool_call_is_dispatched_and_the_loop_goes_round_again():
    p = MockProvider([call(text="hello"), ProviderResponse(text="said hello")])
    assert run(provider=p, registry=registry(),
               user_message="say hello") == "said hello"
    assert len(p.calls) == 2


def test_an_empty_final_answer_returns_an_empty_string():
    p = MockProvider([ProviderResponse(text="")])
    assert run(provider=p, registry=registry(), user_message="hi") == ""


# ── what lands in the transcript ─────────────────────────────────────────

def test_every_turn_is_recorded_in_order():
    p = MockProvider([call(text="hello"), ProviderResponse(text="said hello")])
    t = Transcript()
    run(provider=p, registry=registry(), user_message="say hello",
        transcript=t)
    assert [(m.role, m.blocks[0].kind) for m in t.messages] == [
        ("user", "text"),
        ("assistant", "tool_call"),
        ("user", "tool_result"),
        ("assistant", "text"),
    ]


def test_the_tool_result_reaches_the_transcript():
    # The bug this catches: dispatching a tool and forgetting to append the
    # result. The run still returns an answer; the model never saw the
    # result and the next request is rejected for an unmatched tool_use.
    p = MockProvider([call(text="hello"), ProviderResponse(text="ok")])
    t = Transcript()
    run(provider=p, registry=registry(), user_message="x", transcript=t)
    assert t.messages[2].blocks[0].content == "hello"


def test_the_call_id_survives_from_call_to_result():
    p = MockProvider([call(call_id="toolu_01A", text="hi"),
                      ProviderResponse(text="ok")])
    t = Transcript()
    run(provider=p, registry=registry(), user_message="x", transcript=t)
    assert t.messages[1].blocks[0].id == "toolu_01A"
    assert t.messages[2].blocks[0].call_id == "toolu_01A"


def test_several_calls_in_one_turn_each_get_a_result():
    p = MockProvider([
        ProviderResponse(tool_calls=(
            ToolCallRef(id="a", name="echo", args={"text": "one"}),
            ToolCallRef(id="b", name="echo", args={"text": "two"}))),
        ProviderResponse(text="both done"),
    ])
    t = Transcript()
    run(provider=p, registry=registry(), user_message="x", transcript=t)
    # One assistant message holding both calls, then one result per call.
    assert [b.kind for b in t.messages[1].blocks] == ["tool_call", "tool_call"]
    assert [m.blocks[0].call_id for m in t.messages[2:4]] == ["a", "b"]


# ── what the provider is sent ────────────────────────────────────────────

def test_the_whole_history_is_resent_every_turn():
    # The model is stateless, so each turn carries everything before it.
    # This is the cost that the context chapters exist to manage.
    p = MockProvider([call(text="hello"), ProviderResponse(text="ok")])
    run(provider=p, registry=registry(), user_message="x")
    assert [len(c) for c in p.calls] == [1, 3]


def test_the_registry_schemas_are_offered_to_the_provider():
    p = MockProvider([ProviderResponse(text="done")])
    run(provider=p, registry=registry(), user_message="hi")
    assert [s["name"] for s in p.tools_offered[0]] == ["echo"]


def test_the_system_prompt_rides_on_the_transcript():
    p = MockProvider([ProviderResponse(text="done")])
    run(provider=p, registry=registry(), user_message="hi",
        system="Be concise.")
    assert p.calls[0].system == "Be concise."


# ── the transcript argument ──────────────────────────────────────────────

def test_a_transcript_is_created_when_none_is_given():
    p = MockProvider([ProviderResponse(text="done")])
    run(provider=p, registry=registry(), user_message="hi")   # no raise


def test_the_callers_transcript_is_mutated_in_place():
    # This is how step 10 persists the exchange afterwards.
    p = MockProvider([ProviderResponse(text="done")])
    t = Transcript()
    run(provider=p, registry=registry(), user_message="hi", transcript=t)
    assert len(t) == 2


def test_a_second_run_continues_the_same_conversation():
    p = MockProvider([ProviderResponse(text="first"),
                      ProviderResponse(text="second")])
    t = Transcript()
    run(provider=p, registry=registry(), user_message="one", transcript=t)
    run(provider=p, registry=registry(), user_message="two", transcript=t)
    assert len(t) == 4
    # The second turn was shown everything from the first.
    assert len(p.calls[1]) == 3


def test_no_user_message_means_the_transcript_is_already_ready():
    # What an API does when it stored the question before calling. Appending
    # again would show the model its own prompt twice.
    p = MockProvider([ProviderResponse(text="done")])
    t = Transcript()
    t.append(Message.user_text("already stored"))
    run(provider=p, registry=registry(), transcript=t)
    assert len(t) == 2
    assert p.calls[0].messages[0].blocks[0].text == "already stored"


# ── failures ─────────────────────────────────────────────────────────────

def test_a_failing_tool_does_not_end_the_run():
    # dispatch never raises, so the loop needs no error handling at all.
    p = MockProvider([call(name="nonexistent"),
                      ProviderResponse(text="recovered")])
    t = Transcript()
    assert run(provider=p, registry=registry(), user_message="x",
               transcript=t) == "recovered"
    assert t.messages[2].blocks[0].is_error


def test_a_model_that_never_stops_hits_the_cap():
    p = MockProvider([call(text="again") for _ in range(MAX_ITERATIONS + 5)])
    with pytest.raises(RuntimeError, match="did not finish"):
        run(provider=p, registry=registry(), user_message="loop forever")
    assert len(p.calls) == MAX_ITERATIONS


def test_the_work_done_before_the_cap_is_still_in_the_transcript():
    # The raise discards the return value, but the caller's transcript keeps
    # everything — which is why the loop mutates it rather than owning it.
    p = MockProvider([call(text="again") for _ in range(MAX_ITERATIONS + 5)])
    t = Transcript()
    with pytest.raises(RuntimeError):
        run(provider=p, registry=registry(), user_message="x", transcript=t)
    assert len(t) == 1 + MAX_ITERATIONS * 2