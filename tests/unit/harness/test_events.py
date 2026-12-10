"""accumulate — events in, one ProviderResponse out.

No provider and no network: a stream is an async generator over events, so
every case is a few lines and runs in microseconds.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from harness.errors import StreamTruncated, ToolArgumentsInvalid
from harness.providers.events import (
    StreamEvent,
    TextDelta,
    ToolArgsDelta,
    ToolUseStart,
    Usage,
    accumulate,
)


async def stream(*events: StreamEvent) -> AsyncIterator[StreamEvent]:
    """The smallest thing that satisfies `async for`."""
    for event in events:
        yield event


# ── text ─────────────────────────────────────────────────────────────────

async def test_text_deltas_are_joined_in_order():
    r = await accumulate(stream(
        TextDelta(text="Hel"), TextDelta(text="lo, "),
        TextDelta(text="world")))
    assert r.text == "Hello, world"
    assert r.is_final


async def test_a_text_only_stream_has_no_tool_calls():
    r = await accumulate(stream(TextDelta(text="hi")))
    assert r.tool_calls == ()
    assert not r.is_tool_call


async def test_an_empty_stream_is_neither_final_nor_a_tool_call():
    # text stays None rather than "", or is_final would call this an answer.
    r = await accumulate(stream())
    assert r.text is None
    assert not r.is_final and not r.is_tool_call


# ── tool arguments arriving as fragments ─────────────────────────────────

async def test_partial_json_fragments_are_joined_and_parsed():
    # The whole reason this is a fold: no fragment is valid JSON alone.
    r = await accumulate(stream(
        ToolUseStart(id="t1", name="calc"),
        ToolArgsDelta(id="t1", partial_json='{"expr'),
        ToolArgsDelta(id="t1", partial_json='ession": "2'),
        ToolArgsDelta(id="t1", partial_json='+2"}')))

    assert r.tool_calls[0].name == "calc"
    assert r.tool_calls[0].args == {"expression": "2+2"}
    assert r.is_tool_call and not r.is_final


async def test_a_tool_with_no_arguments_gets_an_empty_dict():
    # A no-argument tool emits no delta at all, which is not an error.
    r = await accumulate(stream(ToolUseStart(id="t1", name="now")))
    assert r.tool_calls[0].args == {}


async def test_whitespace_only_fragments_are_treated_as_no_arguments():
    r = await accumulate(stream(
        ToolUseStart(id="t1", name="now"),
        ToolArgsDelta(id="t1", partial_json="  ")))
    assert r.tool_calls[0].args == {}


async def test_two_tool_calls_keep_the_order_they_were_emitted_in():
    # Results must come back in the order the calls were made, so this
    # ordering is load-bearing, not cosmetic.
    r = await accumulate(stream(
        ToolUseStart(id="a", name="calc"),
        ToolArgsDelta(id="a", partial_json='{"expression": "1+1"}'),
        ToolUseStart(id="b", name="calc"),
        ToolArgsDelta(id="b", partial_json='{"expression": "2+2"}')))

    assert [c.id for c in r.tool_calls] == ["a", "b"]
    assert [c.args["expression"] for c in r.tool_calls] == ["1+1", "2+2"]


async def test_interleaved_fragments_land_under_the_right_call():
    # Nothing promises a provider finishes one tool call before starting
    # the next, so the fold keys fragments by id rather than by recency.
    r = await accumulate(stream(
        ToolUseStart(id="a", name="calc"),
        ToolUseStart(id="b", name="calc"),
        ToolArgsDelta(id="a", partial_json='{"expression": '),
        ToolArgsDelta(id="b", partial_json='{"expression": '),
        ToolArgsDelta(id="a", partial_json='"1+1"}'),
        ToolArgsDelta(id="b", partial_json='"2+2"}')))

    assert [c.args["expression"] for c in r.tool_calls] == ["1+1", "2+2"]


async def test_a_delta_before_its_start_event_does_not_crash():
    # Degrade rather than raise mid-stream: the call survives with no name,
    # and the registry reports an unknown tool the model can correct.
    r = await accumulate(stream(
        ToolArgsDelta(id="t1", partial_json='{"x": 1}')))
    assert r.tool_calls[0].args == {"x": 1}
    assert r.tool_calls[0].name == ""


async def test_text_alongside_a_tool_call_is_kept_but_is_not_final():
    # The model often narrates before calling. Both are carried; is_final
    # is False because the call still has to run.
    r = await accumulate(stream(
        TextDelta(text="Let me work that out."),
        ToolUseStart(id="t1", name="calc"),
        ToolArgsDelta(id="t1", partial_json='{"expression": "2+2"}')))

    assert r.text == "Let me work that out."
    assert r.is_tool_call and not r.is_final


# ── usage ────────────────────────────────────────────────────────────────

async def test_usage_events_are_added_not_replaced():
    # Input tokens arrive at the start of a stream and output tokens at the
    # end, in separate events. Assigning would lose one of them.
    r = await accumulate(stream(
        Usage(input_tokens=120),
        TextDelta(text="hi"),
        Usage(output_tokens=7)))

    assert (r.input_tokens, r.output_tokens) == (120, 7)


async def test_no_usage_events_leave_the_counts_at_zero():
    r = await accumulate(stream(TextDelta(text="hi")))
    assert (r.input_tokens, r.output_tokens) == (0, 0)


# ── on_event ─────────────────────────────────────────────────────────────

async def test_every_event_is_forwarded_to_on_event_in_order():
    # How an SSE endpoint sends text to the browser while this function is
    # still folding: one pass over the stream, serving both purposes.
    seen: list[StreamEvent] = []
    events = [TextDelta(text="a"), ToolUseStart(id="t", name="calc"),
              Usage(output_tokens=3)]

    await accumulate(stream(*events), on_event=seen.append)

    assert seen == events


async def test_on_event_sees_events_even_when_the_fold_discards_them():
    seen: list[StreamEvent] = []
    await accumulate(stream(Usage(input_tokens=5)), on_event=seen.append)
    assert len(seen) == 1


async def test_no_callback_is_fine():
    r = await accumulate(stream(TextDelta(text="hi")))
    assert r.text == "hi"


# ── truncated and malformed streams ──────────────────────────────────────

async def test_a_truncated_stream_is_an_error_not_a_guess():
    # A half-read tool call is worse than a failed turn: the model would be
    # told it called calc with arguments it never chose.
    with pytest.raises(StreamTruncated, match="incomplete tool arguments"):
        await accumulate(stream(
            ToolUseStart(id="t1", name="calc"),
            ToolArgsDelta(id="t1", partial_json='{"expression": "2+')))


async def test_the_error_names_the_tool_and_shows_the_fragment():
    with pytest.raises(StreamTruncated, match="calc"):
        await accumulate(stream(
            ToolUseStart(id="t1", name="calc"),
            ToolArgsDelta(id="t1", partial_json='{"bad')))


async def test_arguments_that_are_not_an_object_are_refused():
    with pytest.raises(ToolArgumentsInvalid, match="not an object"):
        await accumulate(stream(
            ToolUseStart(id="t1", name="calc"),
            ToolArgsDelta(id="t1", partial_json='"just a string"')))


# ── the events themselves ────────────────────────────────────────────────

def test_an_event_is_frozen():
    event = TextDelta(text="hi")
    with pytest.raises(Exception):
        event.text = "changed"


def test_a_misspelled_field_is_refused():
    # extra=forbid: a typo fails loudly instead of producing an event that
    # carries nothing and silently contributes nothing to the fold.
    with pytest.raises(Exception):
        TextDelta(txet="hi")


def test_the_kind_discriminator_is_set_without_being_passed():
    assert TextDelta(text="hi").kind == "text_delta"
    assert ToolUseStart(id="t", name="calc").kind == "tool_use_start"
    assert ToolArgsDelta(id="t", partial_json="{}").kind == "tool_args_delta"
    assert Usage().kind == "usage"