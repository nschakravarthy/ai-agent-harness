from __future__ import annotations

from harness.messages import Message, Transcript
from harness.providers.base import Provider
from harness.tools.registry import ToolRegistry

MAX_ITERATIONS = 20

def run(
    provider:Provider,
    registry:ToolRegistry,
    user_message:str|None = None,
    transcript:Transcript | None = None,
    system:str|None = None
) -> str:
    """
    Drive a conversation till the model gives a final answer
    """
    if transcript is None:
        transcript = Transcript(system=system)
    if user_message is not None:
        transcript.append(Message.user_text(user_message))

    for _ in range(MAX_ITERATIONS):
        response = provider.complete(transcript, registry.schemas())

        # Record what the model said, whichever branch comes next. Hoisted
        # above the check because both branches need it — keeping it inside
        # one of them is how a turn goes missing from the history.
        transcript.append(Message.from_assistant_response(response))

        if response.is_final:
            return response.text or ""

        # No error handling here, and none needed: dispatch never raises, so
        # an unknown tool or a failing one comes back as a result the model
        # reads on the next turn and can correct.
        for ref in response.tool_calls:
            result = registry.dispatch(ref.name, ref.args, ref.id)
            transcript.append(Message.tool_result(result))

    raise RuntimeError(f"agent did not finish in {MAX_ITERATIONS} iterations")
