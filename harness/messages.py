from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal, TYPE_CHECKING
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["user", "assistant", "system"]

# Blocks: Building blocks of a message

if TYPE_CHECKING:
    from harness.providers.base import ProviderResponse

class BlockBase(BaseModel):
    """
    Blocks cannot be edited once they're emitted by the user or the model
    """
    model_config = ConfigDict(frozen = True, extra = "forbid")

class TextBlock(BlockBase):
    """
    A text message from the user or the model
    """
    kind: Literal["text"] = "text"
    text:str

class ToolCall(BlockBase):
    """
    A tool call made by the model
    """
    kind:Literal["tool_call"] = "tool_call"
    id:str
    name:str
    args:dict[str, Any]

class ToolResult(BlockBase):
    """
    The result of a tool call sent back to the model
    """
    kind: Literal["tool_result"] = "tool_result"
    call_id: str
    content: str
    is_error: bool = False

Block =  Annotated[TextBlock | ToolCall | ToolResult, Field(discriminator="kind")]

# Message: One entry in the conversation

class Message(BaseModel):
    model_config = ConfigDict(extra = "forbid")

    id: str = Field(default_factory=lambda: str(uuid4()))
    role: Role
    blocks: list[Block]
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @classmethod
    def user_text(cls, text: str) -> Message:
        return cls(role="user", blocks=[TextBlock(text=text)])

    @classmethod
    def assistant_text(cls, text: str) -> Message:
        return cls(role="assistant", blocks=[TextBlock(text=text)])

    @classmethod
    def assistant_tool_call(cls, call: ToolCall) -> Message:
        return cls(role="assistant", blocks=[call])

    @classmethod
    def tool_result(cls, result: ToolResult) -> Message:
        # A tool result rides on the "user" role. The adapter remaps it for
        # providers that use a dedicated "tool" role, or no role at all.
        return cls(role="user", blocks=[result])
    
    @classmethod
    def from_assistant_response(cls, response: ProviderResponse) -> Message:
        """The one place a transient reply becomes durable history.

        A turn carries tool calls or a final answer, so this picks a branch
        rather than merging them. Several calls in one turn become several
        blocks in one message, which is how both providers expect them back.
        """
        blocks: list[Block] = []
        if response.tool_calls:
            for ref in response.tool_calls:
                blocks.append(
                    ToolCall(id=ref.id, name=ref.name, args=dict(ref.args))
                )
        else:
            blocks.append(TextBlock(text=response.text or ""))
        return cls(role="assistant", blocks=blocks)

# Transcript - One full conversation
class Transcript(BaseModel):
    messages: list[Message] = Field(default_factory=list)
    system: str | None = None

    def append(self, message: Message) -> None:
        self.messages.append(message)

    def last(self) -> Message | None:
        return self.messages[-1] if self.messages else None

    def __len__(self) -> int:
        return len(self.messages)
