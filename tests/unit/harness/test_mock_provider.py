"""providers/mock.py — a provider with no network."""
from __future__ import annotations

import pytest

from harness.messages import Message, Transcript
from harness.providers.base import ProviderResponse, ToolCallRef
from harness.providers.mock import MockProvider

SCHEMAS = [{"name": "calc", "description": "Evaluate arithmetic.",
            "input_schema": {"type": "object"}}]


def script() -> list[ProviderResponse]:
    return [
        ProviderResponse(tool_calls=(ToolCallRef(
            id="c1", name="calc", args={"expression": "2 + 2"}),)),
        ProviderResponse(text="2 + 2 is 4."),
    ]


def test_responses_come_back_in_the_order_they_were_given():
    p = MockProvider(script())
    t = Transcript()
    assert p.complete(t, []).is_tool_call
    assert p.complete(t, []).is_final


def test_running_out_of_responses_raises_rather_than_repeating():
    # More calls than scripted means the loop went somewhere unexpected,
    # which is worth hearing about rather than silently looping.
    p = MockProvider([ProviderResponse(text="only one")])
    t = Transcript()
    p.complete(t, [])
    with pytest.raises(RuntimeError, match="ran out of responses"):
        p.complete(t, [])


def test_it_ignores_the_transcript_entirely():
    # Nothing about the output depends on the input, which is what makes a
    # run reproducible.
    p = MockProvider([ProviderResponse(text="same")])
    weird = Transcript()
    weird.append(Message.user_text("anything at all"))
    assert p.complete(weird, SCHEMAS).text == "same"


def test_it_records_each_transcript_it_was_sent():
    p = MockProvider(script())
    t = Transcript()
    t.append(Message.user_text("what is 2+2?"))
    p.complete(t, [])
    assert len(p.calls) == 1
    assert p.calls[0].messages[0].blocks[0].text == "what is 2+2?"


def test_each_recorded_call_is_a_snapshot_not_a_live_reference():
    # The loop appends to one Transcript across the whole run. If `calls`
    # held the object itself, every entry would show the final state and
    # you could not tell what any single turn was sent.
    p = MockProvider(script())
    t = Transcript()
    t.append(Message.user_text("first"))
    p.complete(t, [])

    t.append(Message.assistant_text("grew after the call"))
    p.complete(t, [])

    assert len(p.calls[0]) == 1      # as it was on call one
    assert len(p.calls[1]) == 2      # as it was on call two
    assert p.calls[0] is not t


def test_it_records_the_tool_schemas_it_was_offered():
    p = MockProvider(script())
    p.complete(Transcript(), SCHEMAS)
    assert p.tools_offered[0] == SCHEMAS


def test_it_is_a_provider_without_inheriting_anything():
    from harness.providers.base import Provider

    assert MockProvider.__bases__ == (object,)
    assert MockProvider([]).name == "mock"

    def takes_a_provider(p: Provider) -> str:
        return p.name

    assert takes_a_provider(MockProvider([])) == "mock"