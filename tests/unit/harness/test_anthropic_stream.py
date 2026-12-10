"""translate — raw Anthropic stream events in, harness StreamEvents out."""
from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

import pytest

from harness.providers.anthropic import StreamState, translate
from harness.providers.events import StreamEvent, ToolArgsDelta


def one(raw: Any, state: StreamState) -> StreamEvent:
    """translate, asserting it produced exactly one event."""
    events = translate(raw, state)
    assert len(events) == 1, events
    return events[0]


def test_an_args_delta_resolves_its_index_to_the_recorded_id():
    state = StreamState()
    translate(NS(type="content_block_start", index=1,
                 content_block=NS(type="tool_use", id="toolu_1", name="calc")),
              state)
    raw = NS(type="content_block_delta", index=1,
             delta=NS(type="input_json_delta", partial_json='{"x": 1}'))
    assert one(raw, state) == ToolArgsDelta(id="toolu_1",
                                            partial_json='{"x": 1}')


@pytest.mark.parametrize("kind", ["ping", "content_block_stop",
                                  "message_stop", "something_new_in_2027"])
def test_events_with_nothing_to_say_are_counted_and_skipped(kind):
    state = StreamState()
    assert translate(NS(type=kind), state) == []
    assert state.ignored[kind] == 1


def test_thinking_deltas_are_skipped_not_fatal():
    state = StreamState()
    assert translate(NS(type="content_block_delta", index=0,
                        delta=NS(type="thinking_delta",
                                 thinking="hmm")), state) == []
    assert translate(NS(type="content_block_delta", index=0,
                        delta=NS(type="signature_delta",
                                 signature="abc")), state) == []
    assert state.ignored["content_block_delta:thinking_delta"] == 1
    assert state.ignored["content_block_delta:signature_delta"] == 1