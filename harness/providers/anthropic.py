"""
The Anthropic adapter with input and output shapes as we've defined,
with transformations when sent to and received from the model. 
"""

from __future__ import annotations

import os
import logging
from typing import Any
from collections import Counter
from collections.abc import AsyncIterator


from harness.errors import (
    ContextTooLong,
    HarnessError,
    ProviderAuthFailed,
    ProviderOverloaded,
    ProviderRefused,
    ProviderTimeout,
    ProviderUnavailable,
)
from harness.messages import Block, Transcript
from harness.providers.base import ProviderResponse, ToolCallRef
from harness.providers.events import (
    StopReason,
    StreamEvent,
    TextDelta,
    ToolArgsDelta,
    ToolUseStart,
    Usage,
    accumulate,
)


from anthropic import Anthropic, AsyncAnthropic
from dotenv import load_dotenv

# Used when neither the constructor nor ANTHROPIC_MODEL names a model.
DEFAULT_MODEL = "claude-sonnet-5-5"

log = logging.getLogger(__name__)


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

class StreamState:
    """What the translator has to remember between raw events.

    Anthropic identifies a streaming content block by its `index`, and the
    tool's `id` arrives only once, in content_block_start. Every later
    argument fragment carries the index and not the id, so the mapping has
    to be held somewhere. That is the whole reason translation is stateful.
    """

    def __init__(self) -> None:
        self.tool_ids: dict[int, str] = {}
        #: Captured but not yet emitted — there is no shape for it, and a
        #: truncated reply looking final is a known gap. 11c gives it one.
        self.stop_reason: str | None = None
        #: Every raw event type we did not translate, counted. Logged once
        #: per stream, so a type Anthropic adds later shows up as a number
        #: climbing rather than as silence.
        self.ignored: Counter[str] = Counter()


def translate(raw: Any, state: StreamState) -> list[StreamEvent]:
    """One raw SDK event to zero or more of our events.

    Zero is the common case: ping, content_block_stop and message_stop
    carry nothing the loop or the UI needs. Returning a list rather than a
    single event is what makes "ignore this" expressible without a
    sentinel.

    Duck-typed on `.type` so a SimpleNamespace works in tests, and with a
    final else so an event type added next year is counted and skipped
    rather than crashing the turn.
    """
    kind = getattr(raw, "type", None)

    if kind == "message_start":
        usage = getattr(getattr(raw, "message", None), "usage", None)
        tokens = getattr(usage, "input_tokens", 0) or 0
        return [Usage(input_tokens=tokens)] if tokens else []

    if kind == "content_block_start":
        # Any, not Any | None: a missing block reads as type None below,
        # which falls through to the ignored branch.
        block: Any = getattr(raw, "content_block", None)
        if getattr(block, "type", None) == "tool_use":
            state.tool_ids[raw.index] = block.id
            return [ToolUseStart(id=block.id, name=block.name)]
        # A text block opening carries no text; a thinking block carries
        # nothing we have a shape for. Both are nothing to emit.
        state.ignored[f"content_block_start:{getattr(block, 'type', '?')}"] += 1
        return []

    if kind == "content_block_delta":
        delta: Any = getattr(raw, "delta", None)
        delta_kind = getattr(delta, "type", None)
        if delta_kind == "text_delta":
            return [TextDelta(text=delta.text)]
        if delta_kind == "input_json_delta":
            call_id = state.tool_ids.get(raw.index)
            if call_id is None:
                # A fragment for a block we never saw open. Dropping it
                # would silently corrupt the arguments, so it is counted
                # and skipped — accumulate would raise on the truncated
                # JSON anyway, which is the honest outcome.
                state.ignored["input_json_delta:no_start"] += 1
                return []
            return [ToolArgsDelta(id=call_id, partial_json=delta.partial_json)]
        # thinking_delta and signature_delta land here.
        state.ignored[f"content_block_delta:{delta_kind}"] += 1
        return []

    if kind == "message_delta":
        events: list[StreamEvent] = []
        stop = getattr(getattr(raw, "delta", None), "stop_reason", None)
        if stop is not None:
            state.stop_reason = stop
            events.append(StopReason(reason=stop))
        tokens = getattr(getattr(raw, "usage", None), "output_tokens", 0) or 0
        if tokens:
            events.append(Usage(output_tokens=tokens))
        return events

    if kind == "error":
        error = getattr(raw, "error", None)
        raise RuntimeError(
            f"stream error: {getattr(error, 'message', None) or error}")

    # ping, content_block_stop, message_stop, and anything new.
    state.ignored[str(kind)] += 1
    return []


def classify(exc: BaseException) -> HarnessError:
    """An SDK exception as one of ours.

    This is the only place in the harness that knows what a 529 means.
    Duck-typed on `status_code` rather than isinstance against the SDK's
    exception classes, so a renamed or newly added class still classifies
    and the tests need no SDK objects.

    Unrecognised failures become ProviderUnavailable — retryable. That is
    the deliberate default: a transient network fault is far more likely
    than a new permanent error, and one wasted retry costs less than
    surfacing a blip to the user as a dead end.
    """
    status = getattr(exc, "status_code", None)
    text = str(exc)

    if status in (401, 403):
        return ProviderAuthFailed(text)
    if status in (429, 529):
        return ProviderOverloaded(text)
    if status == 400:
        lowered = text.lower()
        # The provider reports this as an ordinary 400, so the only way to
        # tell it from a malformed request is the message. Brittle, and the
        # alternative is retrying a request that can never succeed.
        if "too long" in lowered or "max_tokens" in lowered or \
                "context" in lowered or "prompt is too long" in lowered:
            return ContextTooLong(text)
        return ProviderRefused(text)
    if status is not None and status >= 500:
        return ProviderUnavailable(text)
    if "timeout" in type(exc).__name__.lower() or "timed out" in text.lower():
        return ProviderTimeout(text)
    return ProviderUnavailable(text)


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
        async_client: Any | None = None
    ) -> None:
        # Reads .env from the working directory (or a parent). Variables
        # already set in the real environment win, so a deployed container
        # without a .env still works.
        load_dotenv()
        # An explicit argument wins, then ANTHROPIC_MODEL, then the default.
        model = model or os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
        if client is None and async_client is None:
            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "ANTHROPIC_API_KEY is not set; add it to .env "
                    "or the environment"
                )
            client = Anthropic(api_key=api_key)
            async_client = AsyncAnthropic(api_key=api_key)

        self._client = client
        self._async_client = async_client
        self.model = model
        self.max_tokens = max_tokens
    
    def _sync(self) -> Any:
        if self._client is None:
            raise RuntimeError(
                "AnthropicProvider was built with only async_client; "
                "complete() needs client")
        return self._client

    def _async(self) -> Any:
        if self._async_client is None:
            raise RuntimeError(
                "AnthropicProvider was built with only client; "
                "astream()/acomplete() need async_client")
        return self._async_client

    def _request(self, transcript: Transcript,
                 tools: list[dict]) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": _to_anthropic(transcript),
        }
        if transcript.system:
            kwargs["system"] = transcript.system
        if tools:
            kwargs["tools"] = tools
        return kwargs

    def complete(self, transcript: Transcript, tools: list[dict]) -> ProviderResponse:
        return _from_anthropic(self._sync().messages.create(**self._request(transcript, tools)))
    
    
    async def astream(self, transcript: Transcript, tools: list[dict]) -> AsyncIterator[StreamEvent]:
        """Our events, one HTTP request, yielded as they arrive."""
        state = StreamState()
        # Outside the try: a provider built without an async client is our
        # misconfiguration, not a provider failure to classify and retry.
        client = self._async()
        try:
            stream = await client.messages.create(
                stream=True, **self._request(transcript, tools))
        except HarnessError:
            raise
        except Exception as exc:
            # Nothing has been yielded, so this is the retryable window.
            raise classify(exc) from exc
        try:
            async for raw in stream:
                for event in translate(raw, state):
                    yield event
        except HarnessError:
            raise
        except Exception as exc:
            raise classify(exc) from exc
        finally:
            await stream.close()
            if state.ignored:
                log.debug("stream events not translated: %s", dict(state.ignored))

    
    async def acomplete(self, transcript: Transcript,
                        tools: list[dict]) -> ProviderResponse:
        """The non-streaming answer, over the streaming transport.

        Same ProviderResponse the sync path returns. Useful on its own, and
        it is the proof that the fold is faithful: if acomplete and
        complete disagree, one of the two adapters is wrong.
        """
        return await accumulate(self.astream(transcript, tools))
        

