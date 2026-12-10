"""
Streaming events and aggregating them into one response.
A streaming API returns several small events, so that the user 
can watch the process. The loop still needs a single answer, so
we need to stitch them back together into a ProviderResponse.

We will write an adapter for each provider that must emit events that satisfy
these, translating if its API does not:

  * Usage is incremental. The fold adds. A provider reporting cumulative
    totals per chunk must emit one Usage at the end, or emit differences.
  * partial_json fragments for one id, concatenated in arrival order, form
    exactly one valid JSON object.
  * An id is stable across every event for that call and unique within the
    response. A provider identifying calls positionally must resolve the
    index to an id before emitting.
  * TextDelta text, concatenated in order, is the whole reply. No overlap.
  * One response, one candidate.

"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from harness.providers.base import ProviderResponse, ToolCallRef
from harness.errors import StreamTruncated, ToolArgumentsInvalid

class EventBase(BaseModel):
    """
    Events are values, read once and discarded.
    Same rules as blocks
    """
    model_config = ConfigDict(frozen = True, extra = "forbid")

class TextDelta(EventBase):
    """
    A text event from the model
    """
    kind: Literal["text_delta"] = "text_delta"
    text:str

class ToolUseStart(EventBase):
    """A tool call has begun. The name is known; the arguments are not yet."""

    kind: Literal["tool_use_start"] = "tool_use_start"
    id: str
    name: str


class ToolArgsDelta(EventBase):
    """One fragment of the JSON arguments for `id`. Not valid JSON alone."""

    kind: Literal["tool_args_delta"] = "tool_args_delta"
    id: str
    partial_json: str


class Usage(EventBase):
    """Token counts. Providers send these at both ends of a stream, so the
    fold adds rather than replaces."""

    kind: Literal["usage"] = "usage"
    input_tokens: int = 0
    output_tokens: int = 0

class StopReason(EventBase):
    """Why the model stopped. Earns its place because "max_tokens" is the
    difference between a finished answer and one cut off mid-word."""

    kind: Literal["stop_reason"] = "stop_reason"
    reason: str


StreamEvent = Annotated[
    TextDelta | ToolUseStart | ToolArgsDelta | Usage | StopReason,
    Field(discriminator="kind"),
]


async def accumulate(
    events: AsyncIterator[StreamEvent],
    on_event: Callable[[StreamEvent], None] | None = None
) -> ProviderResponse:
    """
    Aggregate a stream of events into a ProviderResponse.
    on_event is called for every event as it arrives, forwards text
    to the browser as the function builds the result
    """
    text_parts: list[str] = []
    stop_reason:str | None = None
    names: dict[str, str] = {}
    fragments: dict[str, list[str]] = {}
    order: list[str] = [] #The order tool calls were emitted in is the order their results must come back in, so it is tracked on purpose.
    input_tokens = 0
    output_tokens = 0

    async for event in events:
        if on_event is not None:
            on_event(event)
        
        if isinstance(event, TextDelta):
            text_parts.append(event.text)
        elif isinstance(event, ToolUseStart):
            if event.id not in names:
                order.append(event.id)
            names[event.id] = event.name
            fragments.setdefault(event.id, [])
        elif isinstance(event, ToolArgsDelta):
            # setdefault, not [event.id], because a provider that sends a
            # delta before its start event would otherwise be a KeyError
            # mid-stream — a crash instead of a degraded response.
            if event.id not in fragments:
                order.append(event.id)
            fragments.setdefault(event.id, []).append(event.partial_json)
        elif isinstance(event, Usage):
            # Added, not assigned: input tokens arrive at the start and
            # output tokens at the end, in separate events.
            input_tokens += event.input_tokens
            output_tokens += event.output_tokens
        elif isinstance(event, StopReason):
            # Last one wins. Unlike usage, this is a single fact about the
            # turn, not a running total.
            stop_reason = event.reason

    tool_calls = tuple(
        ToolCallRef(
            id=call_id,
            name=names.get(call_id, ""),
            args=_parse_args(names.get(call_id, call_id),
                             "".join(fragments.get(call_id, []))),
        )
        for call_id in order
    )

    return ProviderResponse(
        # None, not "", when nothing was said: is_final tests for
        # `text is not None`, so an empty string would read as a final
        # answer of no words.
        text="".join(text_parts) if text_parts else None,
        tool_calls=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        stop_reason=stop_reason
    )


def _parse_args(name: str, raw: str) -> dict:
    """The joined fragments, as a dict.

    A tool with no arguments emits no delta at all, so empty is `{}` rather
    than an error. Anything else that will not parse is a truncated stream,
    and a half-read tool call is worse than a failed turn: the model would
    be told it called the tool with arguments it never chose.
    """
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StreamTruncated(
            f"incomplete tool arguments for {name!r}: {raw[:120]!r}") from exc
    if not isinstance(parsed, dict):
        raise ToolArgumentsInvalid(
            f"tool arguments for {name!r} are not an object: {raw[:120]!r}")
    return parsed



