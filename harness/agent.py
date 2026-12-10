from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from harness.messages import Message, Transcript, ToolResult
from harness.providers.base import Provider, AsyncProvider
from harness.providers.events import TextDelta, ToolArgsDelta, ToolUseStart, Usage, accumulate, StopReason
from harness.tools.registry import ToolRegistry
from harness.errors import IterationCapReached
from harness.retry import RetryPolicy, with_retry

MAX_ITERATIONS = 20

class Truncated(BaseModel):
    """The answer is complete as far as it goes, and it stops mid-thought.

    An event rather than an error on purpose. The partial text is real and
    the user should see it; what they also need is to be told it is cut
    off, instead of reading a sentence that ends in the middle and assuming
    the model is broken.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["truncated"] = "truncated"
    output_tokens: int = 0


class ToolResultReady(BaseModel):
    """A tool has run. Nothing from a provider; the loop made this.

    A provider stream never carries a tool result, because at the moment
    the stream closes nobody knows what the result is — the tool has not
    run yet. This is the loop reporting its own half of the conversation so
    a UI can stop saying "searching…".
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["tool_result_ready"] = "tool_result_ready"
    call_id: str
    name: str
    content: str
    is_error: bool = False

#: What on_event receives: everything a provider sent, plus the loop's own.
#: A superset of StreamEvent rather than an addition to it, because
#: accumulate folds provider events and must not be handed events it would
#: have to ignore.
AgentEvent = Annotated[TextDelta | ToolUseStart | ToolArgsDelta | Usage | ToolResultReady|StopReason|Truncated, Field(discriminator="kind")]


def run(
    provider:Provider,
    registry:ToolRegistry,
    user_message:str|None = None,
    transcript:Transcript | None = None,
    system:str|None = None
) -> str:
    """
    Drive a conversation till the model gives a final answer
    """
    if transcript is None:
        transcript = Transcript(system=system)
    if user_message is not None:
        transcript.append(Message.user_text(user_message))

    for _ in range(MAX_ITERATIONS):
        response = provider.complete(transcript, registry.schemas())

        # Record what the model said, whichever branch comes next. Hoisted
        # above the check because both branches need it — keeping it inside
        # one of them is how a turn goes missing from the history.
        transcript.append(Message.from_assistant_response(response))

        if response.is_final:
            return response.text or ""

        # No error handling here, and none needed: dispatch never raises, so
        # an unknown tool or a failing one comes back as a result the model
        # reads on the next turn and can correct.
        for ref in response.tool_calls:
            result = registry.dispatch(ref.name, ref.args, ref.id)
            transcript.append(Message.tool_result(result))

    raise RuntimeError(f"agent did not finish in {MAX_ITERATIONS} iterations")

async def arun(provider: AsyncProvider, registry: ToolRegistry,
               user_message: str | None = None,
               transcript: Transcript | None = None,
               system: str | None = None,
               on_event: Callable[[AgentEvent], None] | None = None,
               retry: RetryPolicy | None = None,
               on_retry: Callable[[int, float, Exception], None] | None = None
               ) -> str:
    """The same loop, awaiting a stream, reporting as it goes.

    Identical in shape to run() on purpose: the only differences are the
    await, the on_event forwarding, and dispatch moving to a thread. If the
    two ever diverge in behaviour, one of them has a bug.

    Cancellation is not handled here. When the caller is cancelled — a user
    closing the tab — CancelledError propagates out of the await and the
    function unwinds, closing the provider's stream on the way. The
    transcript keeps every turn that completed, because it is mutated in
    place rather than owned, so a cancelled run can still be persisted or
    inspected.
    """
    if transcript is None:
        transcript = Transcript(system=system)
    if user_message is not None:
        transcript.append(Message.user_text(user_message))

    # A factory, not a stream: with_retry needs a fresh one per attempt,
    # and a failed async generator cannot be rewound. It closes over
    # `transcript`, so every attempt and every turn sends the history as it
    # stands now rather than a snapshot from when the loop started.
    def make_stream():
        return provider.astream(transcript, registry.schemas())

    for _ in range(MAX_ITERATIONS):
        response = await accumulate(
            with_retry(make_stream, policy=retry, on_retry=on_retry),
            on_event=on_event,
        )
        transcript.append(Message.from_assistant_response(response))

        if response.is_final:
            if response.truncated and on_event is not None:
                on_event(Truncated(output_tokens=response.output_tokens))
            return response.text or ""

        for ref in response.tool_calls:
            # to_thread, not a bare call: dispatch is synchronous and tools
            # block — web_search does a 10-second HTTP request. Calling it
            # directly here would stall the event loop and freeze every
            # other request in the process for the duration.
            result: ToolResult = await asyncio.to_thread(
                registry.dispatch, ref.name, ref.args, ref.id)
            transcript.append(Message.tool_result(result))
            if on_event is not None:
                on_event(ToolResultReady(
                    call_id=ref.id, name=ref.name,
                    content=result.content, is_error=result.is_error))

    raise IterationCapReached(f"agent did not finish in {MAX_ITERATIONS} iterations")