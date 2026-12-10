from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel, ConfigDict

from harness.messages import Transcript

if TYPE_CHECKING:
    # events.py imports from this module, so only the type checker may follow this edge.
    from harness.providers.events import StreamEvent

class ToolCallRef(BaseModel):
    """
    One tool call made by the agent loop.
    This is different from ToolCall in messages, it is the hand off from the model, read once and discarded.
    ToolCall in Messages is the durable block stored in the transcript
    """
    model_config = ConfigDict(frozen = True)

    id: str
    name:str
    args: dict[str, Any]

class ProviderResponse(BaseModel):
    """
    The response from one API call to the model. 
    Carries either a tool call or a final response, not both.
    """
    model_config = ConfigDict(frozen = True, extra = "forbid")

    text:str|None = None
    tool_calls: tuple[ToolCallRef, ...] = ()
    input_tokens:int = 0
    output_tokens:int = 0
    #: Why the model stopped ("end_turn", "tool_use", "max_tokens", …), or
    #: None when the provider did not say. Read by `truncated`.
    stop_reason: str | None = None

    @property
    def is_tool_call(self) -> bool:
        return len(self.tool_calls) > 0
    
    @property
    def is_final(self) -> bool:
        return self.text is not None and not self.tool_calls
    
    @property
    def truncated(self) -> bool:
        """The model ran out of room, so the text stops mid-thought.

        Deliberately not folded into is_final. A truncated reply IS the
        final answer for this turn — there is nothing more coming and
        retrying produces the same cut-off. The caller returns it and says
        so; it does not pretend the turn is unfinished.
        """
        return self.stop_reason == "max_tokens"
    
class Provider(Protocol):
    name: str

    def complete(self, transcript: Transcript,
                 tools: list[dict]) -> ProviderResponse:
        ...
    
class AsyncProvider(Protocol):
    """
    A provider that answers in chunks. 
    Separate from provider because the async loop needs only astream.
    """

    name:str

    def astream(self, transcript: Transcript,
                tools: list[dict]) -> AsyncIterator[StreamEvent]: ...
