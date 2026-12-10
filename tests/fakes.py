# tests/fakes.py
"""Scripted async providers, shared by the integration and e2e tiers.

Not in conftest.py: these are imported by name, not injected as fixtures,
and a module you import is easier to follow than a fixture you have to go
looking for.
"""
from __future__ import annotations

import asyncio
import json

from harness.providers.base import ProviderResponse
from harness.providers.events import (
    TextDelta, ToolArgsDelta, ToolUseStart, Usage,
)


class SlowMock:
    """Replays scripted responses as events, with a pause between each.

    The pause matters: without it every event is already in the queue
    before the first yield, and a test cannot tell streaming from
    buffering.
    """

    name = "slow-mock"

    def __init__(self, responses: list[ProviderResponse],
                 gap: float = 0.01) -> None:
        self._responses = list(responses)
        self._index = 0
        self.gap = gap
        self.closed = 0

    async def astream(self, transcript, tools):
        response = self._responses[self._index]
        self._index += 1
        try:
            yield Usage(input_tokens=100)
            if response.text:
                for i in range(0, len(response.text), 4):
                    await asyncio.sleep(self.gap)
                    yield TextDelta(text=response.text[i:i + 4])
            for ref in response.tool_calls:
                yield ToolUseStart(id=ref.id, name=ref.name)
                yield ToolArgsDelta(id=ref.id,
                                    partial_json=json.dumps(ref.args))
        finally:
            self.closed += 1


class Hanger:
    """Streams one delta, then hangs. A model caught mid-sentence."""

    name = "hanger"

    def __init__(self) -> None:
        self.closed = False

    async def astream(self, transcript, tools):
        try:
            yield TextDelta(text="I am thinking")
            await asyncio.sleep(30)
        finally:
            self.closed = True


class Boom:
    """Fails before emitting anything."""

    name = "boom"

    def __init__(self, message: str = "provider down") -> None:
        self.message = message

    async def astream(self, transcript, tools):
        raise RuntimeError(self.message)
        yield       # unreachable, but required to make this a generator