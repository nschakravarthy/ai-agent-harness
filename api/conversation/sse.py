# api/conversation/sse.py
"""Agent events out of a run, as server-sent events.

Two tasks are structurally required here. `arun` pushes events through a
*callback*; StreamingResponse needs something that *yields*. A callback
cannot yield, so one task drives the agent and pushes into a queue, and the
generator drains the queue. The queue is the smallest bridge between the
two shapes.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from harness.agent import AgentEvent
from harness.errors import (
    ContextTooLong,
    HarnessError,
    IterationCapReached,
    ProviderOverloaded,
    StreamTruncated,
)

log = logging.getLogger(__name__)

#: Sentinel meaning "no more frames". A dedicated object rather than None
#: so a payload that happened to be falsy could never end the stream.
_DONE = object()


def frame(payload: dict[str, Any]) -> str:
    """One server-sent event.

    The blank line is the delimiter and it is not optional — without the
    second newline the browser buffers the frame waiting for the end of it,
    and nothing appears until the next one arrives.
    """
    return f"data: {json.dumps(payload)}\n\n"


def to_payload(event: AgentEvent) -> dict[str, Any] | None:
    """What the browser is told. Not every event is worth sending."""
    if event.kind == "text_delta":
        return {"type": "text", "text": event.text}
    if event.kind == "tool_use_start":
        return {"type": "tool_start", "name": event.name}
    if event.kind == "tool_result_ready":
        return {"type": "tool_end", "name": event.name,
                "is_error": event.is_error}
    if event.kind == "truncated":
        # The text already streamed is real; this says it stops mid-thought
        # so the UI can mark it rather than leaving the user to wonder.
        return {"type": "truncated"}
    # tool_args_delta is partial JSON the user cannot read, and usage and
    # stop_reason are for our ledger, not theirs.
    return None


#: What the user is told, by kind of failure. Only these four are worth
#: distinguishing to a person: everything else is "try again" or "we broke
#: it", and a user can do nothing with the difference.
USER_MESSAGES: dict[type[HarnessError], str] = {
    ProviderOverloaded: "The assistant is busy. Please try again in a moment.",
    ContextTooLong: "This conversation is too long to continue. "
                    "Please start a new one.",
    IterationCapReached: "The assistant could not finish this request.",
    StreamTruncated: "The reply was cut off. Please try again.",
}


def error_payload(exc: BaseException) -> dict[str, Any]:
    """One failure as a frame.

    `kind` is for the client to branch on — a ContextTooLong should offer a
    new conversation, an overload should offer a retry button. `detail` is
    for the person to read.

    An auth failure deliberately falls through to the generic message: our
    key being wrong is not the user's problem and naming it tells an
    attacker something. It is in the log, where it belongs.
    """
    if isinstance(exc, HarnessError):
        return {"type": "error", "kind": type(exc).__name__,
                "detail": USER_MESSAGES.get(
                    type(exc), "The assistant is unavailable. "
                               "Please try again.")}
    return {"type": "error", "kind": "Unknown",
            "detail": "The assistant is unavailable. Please try again."}


async def run_to_queue(
    queue: asyncio.Queue,
    run_coro: Awaitable[str],
    after: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Drive one run, persist it, then put a terminator on the queue."""
    try:
        answer = await run_coro
        if after is not None:
            # Before the done frame, deliberately. A client that receives
            # done knows the turn is stored; one that does not, knows it
            # read an answer that may not survive a reload.
            await after()
        await queue.put({"type": "done", "reply": answer})
    except asyncio.CancelledError:
        # The client disconnected. Re-raised rather than swallowed so the
        # task really ends, and `after` is never reached — a cancelled turn
        # writes nothing, so there is no half-turn in the database.
        raise
    except HarnessError as exc:
        # Expected failures: logged at warning, not as a traceback. A 529
        # is the provider having a bad minute, not a bug in our code, and
        # stack traces for it drown out the ones that matter.
        log.warning("turn failed: %s: %s", type(exc).__name__, exc)
        await queue.put(error_payload(exc))
    except Exception as exc:
        # Unexpected: a traceback, because this one is ours.
        log.exception("turn failed unexpectedly")
        await queue.put(error_payload(exc))
    finally:
        await queue.put(_DONE)


async def sse_stream(
    make_run: Callable[[Callable[[AgentEvent], None]], Awaitable[str]],
    after: Callable[[], Awaitable[None]] | None = None,
) -> AsyncIterator[str]:
    """Events out of a run, as SSE frames, cancelling the run on disconnect.

    `make_run` is a factory rather than a coroutine because the callback it
    needs does not exist until this function has built the queue.
    """
    queue: asyncio.Queue = asyncio.Queue()

    def on_event(event: AgentEvent) -> None:
        payload = to_payload(event)
        if payload is not None:
            # put_nowait, not await put: on_event is a plain function called
            # from inside accumulate's loop. An unbounded queue never
            # blocks, so nothing is dropped and the fold is never stalled.
            queue.put_nowait(payload)

    task = asyncio.create_task(run_to_queue(queue, make_run(on_event), after))
    try:
        while True:
            item = await queue.get()
            if item is _DONE:
                return
            yield frame(item)
    finally:
        # Reached when the client disconnects, because Starlette closes this
        # generator. Without the cancel the run keeps going, keeps calling
        # the model, and keeps billing for an answer nobody will read.
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)