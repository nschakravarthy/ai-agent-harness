from __future__ import annotations

from typing import Any, Protocol
from pydantic import BaseModel, ConfigDict

from harness.messages import Transcript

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

    @property
    def is_tool_call(self) -> bool:
        return len(self.tool_calls) > 0
    
    @property
    def is_final(self) -> bool:
        return self.text is not None and not self.tool_calls
    
class Provider(Protocol):
    name: str

    def complete(self, transcript: Transcript,
                 tools: list[dict]) -> ProviderResponse:
        ...