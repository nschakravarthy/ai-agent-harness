from __future__ import annotations

from harness.messages import Transcript
from harness.providers.base import ProviderResponse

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