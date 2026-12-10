"""arun — the async loop, streaming and cancellation."""
from __future__ import annotations

import asyncio

import pytest

from harness.agent import AgentEvent, arun
from harness.providers.base import ProviderResponse
from harness.providers.events import TextDelta
from harness.providers.mock import MockProvider
from harness.tools.decorator import tool
from harness.tools.registry import ToolRegistry


@tool(side_effects={"read"})
def echo(text: str) -> str:
    """Return the text unchanged."""
    return text


def registry() -> ToolRegistry:
    return ToolRegistry(tools=[echo])


async def test_text_arrives_in_several_deltas_before_the_answer():
    p = MockProvider([ProviderResponse(text="twenty one is the answer")])
    seen: list[AgentEvent] = []

    answer = await arun(provider=p, registry=registry(), user_message="x",
                        on_event=seen.append)

    deltas = [e for e in seen if isinstance(e, TextDelta)]
    assert len(deltas) > 1                       # streamed, not one lump
    assert "".join(d.text for d in deltas) == answer


class SlowProvider:
    """Streams one delta, then hangs — a model mid-sentence."""

    name = "slow"

    def __init__(self) -> None:
        self.closed = False

    async def astream(self, transcript, tools):
        try:
            yield TextDelta(text="I am thinking")
            await asyncio.sleep(60)
            yield TextDelta(text=" ...never arrives")
        finally:
            self.closed = True


async def test_cancelling_a_run_propagates_and_closes_the_stream():
    p = SlowProvider()
    seen: list[AgentEvent] = []
    task = asyncio.create_task(
        arun(provider=p, registry=registry(), user_message="x",
             on_event=seen.append))

    await asyncio.sleep(0.05)          # let the first delta through
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(seen) == 1              # what the user already saw
    assert p.closed                    # the generator's finally ran