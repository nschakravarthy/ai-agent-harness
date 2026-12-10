"""sse_stream and arun together: the queue, the ordering, cancellation.

No HTTP and no database. These call sse_stream directly, which is the only
way to test what Starlette does to the generator on disconnect —
ASGITransport never reports a disconnect at all.
"""
from __future__ import annotations

import asyncio


from api.conversation.sse import sse_stream
from harness.agent import arun
from harness.providers.base import ProviderResponse
from harness.tools.registry import ToolRegistry
from harness.tools.std import calc
from tests.fakes import Boom, Hanger, SlowMock


def stream_for(provider, after=None):
    """sse_stream wired to a real arun over a scripted provider."""
    return sse_stream(
        lambda on_event: arun(provider=provider,
                              registry=ToolRegistry(tools=[calc]),
                              user_message="x", on_event=on_event),
        after=after)


async def test_after_runs_before_the_done_frame():
    # The order the whole atomicity story rests on: persist, then say done.
    # A client that receives done knows the turn is stored.
    order: list[str] = []

    async def after():
        order.append("persisted")

    async for raw in stream_for(SlowMock([ProviderResponse(text="saved")]),
                                after=after):
        if '"done"' in raw:
            order.append("done")

    assert order == ["persisted", "done"]


async def test_a_cancelled_run_never_persists():
    called: list[int] = []

    async def after():
        called.append(1)

    hanger = Hanger()
    gen = stream_for(hanger, after=after)
    await gen.__anext__()            # one frame reached the client
    await gen.aclose()               # the disconnect
    await asyncio.sleep(0.05)

    assert called == []              # no half-turn in the database
    assert hanger.closed             # and the run really stopped


async def test_a_failed_run_does_not_persist_either():
    called: list[int] = []

    async def after():
        called.append(1)

    frames = [raw async for raw in stream_for(Boom(), after=after)]

    assert called == []
    assert '"error"' in frames[-1]


async def test_closing_the_stream_cancels_the_run():
    """What Starlette does to the generator when a client disconnects.

    Tested here rather than through ASGITransport, which does not
    propagate disconnect: a test written against it passes only because
    the hanging sleep eventually finishes, which proves nothing. The
    real-socket version is in the e2e tier.
    """
    hanger = Hanger()
    gen = stream_for(hanger)

    first = await gen.__anext__()
    assert "thinking" in first

    await gen.aclose()
    await asyncio.sleep(0.05)
    assert hanger.closed


async def test_the_events_a_user_cannot_read_are_not_sent():
    from harness.providers.base import ToolCallRef

    provider = SlowMock([
        ProviderResponse(tool_calls=(ToolCallRef(id="t1", name="calc",
                                                 args={"expression": "2*9"}),)),
        ProviderResponse(text="18")])

    frames = [raw async for raw in stream_for(provider)]
    body = "".join(frames)

    assert "tool_args_delta" not in body     # partial JSON
    assert "input_tokens" not in body        # our ledger, not theirs
    assert '"tool_start"' in body and '"tool_end"' in body