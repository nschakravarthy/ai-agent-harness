from __future__ import annotations

import json
from collections.abc import AsyncIterator

from harness.messages import Transcript
from harness.providers.base import ProviderResponse
from harness.providers.events import StreamEvent, TextDelta, ToolArgsDelta, ToolUseStart, Usage

class MockProvider:
    """
    Replays a script of responses, one per call. 
    It is used for testing as we cannot assert tests on real model calls. 
    It does not call any APIs and inherits the Provider protocol
    """
    name = "mock"

    def __init__(self, responses: list[ProviderResponse]) -> None:
        self._responses = responses
        self._index = 0
        self.calls:list[Transcript] = []
        self.tools_offered:list[list[dict]] = []
    
    def complete(self, transcript: Transcript, tools: list[dict]) -> ProviderResponse:
        """
        The mock provider does not use a Transcript. We pass it to the function to comply with the Provider protocol.
        This function only returns each ProviderResponse from self._responses. 
        """
        if self._index >= len(self._responses):
            raise RuntimeError( f"mock ran out of responses after {self._index} calls")
        
        # Snapshot each turn: the loop appends to this one Transcript, so
        # storing it live would make every entry show the final state. Deep copy 
        # so that the message list is not shared
        self.calls.append(transcript.model_copy(deep=True))
        self.tools_offered.append(list(tools))

        response = self._responses[self._index]
        self._index+=1
        return response
    
    async def astream(self, transcript: Transcript,
                      tools: list[dict]) -> AsyncIterator[StreamEvent]:
        """The scripted response, taken apart into events.

        Deliberately derived from the same ProviderResponse the sync path
        replays, rather than scripted separately. One script drives both
        paths, so a test cannot pass on one and fail on the other — and
        feeding it back through accumulate must reproduce the response it
        came from.
        """
        response = self.complete(transcript, tools)
        if response.input_tokens:
            yield Usage(input_tokens=response.input_tokens)
        if response.text:
            # Split into several deltas so a consumer that assumes one
            # chunk per turn fails here rather than in production.
            for i in range(0, len(response.text), 8):
                yield TextDelta(text=response.text[i:i + 8])
        for ref in response.tool_calls:
            yield ToolUseStart(id=ref.id, name=ref.name)
            raw = json.dumps(ref.args)
            mid = len(raw) // 2
            yield ToolArgsDelta(id=ref.id, partial_json=raw[:mid])
            yield ToolArgsDelta(id=ref.id, partial_json=raw[mid:])
        if response.output_tokens:
            yield Usage(output_tokens=response.output_tokens)