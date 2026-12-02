"""
The Anthropic adapter with input and output shapes as we've defined,
with transformations when sent to and received from the model. 
"""

from __future__ import annotations

import os
from typing import Any

from harness.messages import Block, Transcript
from harness.providers.base import ProviderResponse, ToolCallRef

from anthropic import Anthropic
from dotenv import load_dotenv

# Used when neither the constructor nor ANTHROPIC_MODEL names a model.
DEFAULT_MODEL = "claude-sonnet-5-5"


# Outbound: Transcript in our shape to an API call to Anthropic
def _block_to_anthropic(block:Block) -> dict[str, Any]:
    """
    Translate one block 
    """
    if block.kind == "text":
        return {"type":"text", "text":block.text}
    if block.kind == "tool_call":
        return {
            "type": "tool_use",
            "id": block.id,
            "name": block.name,
            "input": block.args,
        }
    if block.kind == "tool_result":
        return {
            "type": "tool_result",
            "tool_use_id": block.call_id,
            "content": block.content,
            "is_error": block.is_error,
        }
    raise ValueError(f"cannot translate block kind {block.kind!r}")

def _to_anthropic(transcript:Transcript) -> list[dict[str, Any]]:
    """
    Build the messages list, merging messages of the same role.
    Two rules:
    1. Roles must alternate, user/assistant/user...
    2. Every tool use should have a tool result in the next user message.
    
    A turn with two tool calls gives us one assistant message and then two
    separate user messages, one per result. Sent as-is that is two user
    messages in a row and the API rejects the whole request. So consecutive
    same-role messages become one message holding all their blocks.
    """
    out: list[dict[str, Any]] = []
    for message in transcript.messages:
        if message.role == "system":
            # Anthropic takes the system prompt as its own top-level
            # parameter, not as a message. Raising beats dropping it: a
            # silently missing system prompt looks like a bad model, not
            # like a bug here.
            raise ValueError(
                "system messages are not sent in the messages list; "
                "put the system prompt in Transcript.system"
            )
        content = [_block_to_anthropic(b) for b in message.blocks]
        if out and out[-1]["role"] == message.role:
            out[-1]["content"].extend(content)
        else:
            out.append({"role": message.role, "content": content})
    return out

# Inbound: Anthropic's response transformed to our ProviderResponse
def _from_anthropic(message: Any) -> ProviderResponse:
    """
    Read one SDK Message into a ProviderResponse. 
    Duck types on type and not on isinstance
    """
    texts: list[str] = []
    calls: list[ToolCallRef] = []

    for block in message.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            calls.append(
                ToolCallRef(id=block.id, name=block.name,
                            args=dict(block.input or {}))
            )
    usage = getattr(message, "usage", None)
    return ProviderResponse(
        # None, not "", when the model said nothing: is_final tests for
        # `text is not None`, so an empty string would read as a final
        # answer of no words.
        text="".join(texts) if texts else None,
        tool_calls=tuple(calls),
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
    )

# The Anthropic Provider
class AnthropicProvider:
    """A real model behind the Provider protocol.

    Inherits nothing, declares no base class: `name` and `complete` are all
    the protocol asks for, and mypy checks the match where it is used.
    """

    name = "anthropic"

    def __init__(
        self,
        model: str | None = None,
        max_tokens: int = 4096,
        client: Any | None = None,
    ) -> None:
        # Reads .env from the working directory (or a parent). Variables
        # already set in the real environment win, so a deployed container
        # without a .env still works.
        load_dotenv()
        # An explicit argument wins, then ANTHROPIC_MODEL, then the default.
        model = model or os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
        if client is None:
            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "ANTHROPIC_API_KEY is not set; add it to .env "
                    "or the environment"
                )
            client = Anthropic(api_key=api_key)
        self._client = client
        self.model = model
        self.max_tokens = max_tokens

    def complete(self, transcript: Transcript,
                 tools: list[dict]) -> ProviderResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            # Required by the API, with no default. Too low and replies get
            # truncated mid-sentence; it is a cap, not a reservation, so a
            # generous number costs nothing unused.
            "max_tokens": self.max_tokens,
            "messages": _to_anthropic(transcript),
        }
        if transcript.system:
            kwargs["system"] = transcript.system
        if tools:
            # Omitted entirely when empty. An empty list is not the same as
            # "no tools" to every provider, and this one has no reason to
            # see the key at all.
            kwargs["tools"] = tools

        return _from_anthropic(self._client.messages.create(**kwargs))
        

