"""The whole harness, working together.

Every component is the real one — loop, registry, decorator, the standard
tools, the typed transcript. Only the model is scripted, because a real
model's choices cannot be asserted on.

Needs no database and no network; the database tiers arrive once the API is
wired.
"""
from __future__ import annotations

from harness.agent import run
from harness.messages import Transcript
from harness.providers.base import ProviderResponse, ToolCallRef
from harness.providers.mock import MockProvider
from harness.tools.registry import ToolRegistry
from harness.tools.std import calc, read_file, write_file


def tools() -> ToolRegistry:
    return ToolRegistry(tools=[calc, read_file, write_file])


def call(name: str, call_id: str, **args: object) -> ProviderResponse:
    return ProviderResponse(tool_calls=(
        ToolCallRef(id=call_id, name=name, args=dict(args)),))


def test_a_real_tool_runs_and_its_output_reaches_the_answer():
    provider = MockProvider([
        call("calc", "c1", expression="17*23-100"),
        ProviderResponse(text="17 times 23 is 391, minus 100 gives 291."),
    ])
    t = Transcript(system="Be concise.")
    answer = run(provider=provider, registry=tools(),
                 user_message="What is 17 times 23, minus 100?", transcript=t)

    assert answer == "17 times 23 is 391, minus 100 gives 291."
    # calc actually ran: 291 is in the transcript, not in the script.
    assert t.messages[2].blocks[0].content == "291"


def test_two_different_tools_across_three_turns(tmp_path):
    target = tmp_path / "note.txt"
    provider = MockProvider([
        call("write_file", "c1", path=str(target), content="hello world"),
        call("read_file", "c2", path=str(target)),
        ProviderResponse(text="The file contained 'hello world'."),
    ])
    t = Transcript()
    answer = run(provider=provider, registry=tools(),
                 user_message="write hello world then read it back",
                 transcript=t)

    assert answer == "The file contained 'hello world'."
    assert target.read_text() == "hello world"      # the side effect happened
    assert t.messages[4].blocks[0].content == "hello world"
    assert len(t) == 6
    # 1 message, then 3, then 5: the whole history goes out every turn.
    assert [len(c) for c in provider.calls] == [1, 3, 5]


def test_the_model_can_recover_from_its_own_mistake():
    # It asks for a tool that does not exist, is told what does exist, and
    # tries again. The run survives, which is the point of dispatch never
    # raising.
    provider = MockProvider([
        call("calculator", "c1", expression="2+2"),
        call("calc", "c2", expression="2+2"),
        ProviderResponse(text="4"),
    ])
    t = Transcript()
    assert run(provider=provider, registry=tools(),
               user_message="what is 2+2?", transcript=t) == "4"

    correction = t.messages[2].blocks[0]
    assert correction.is_error
    assert "calc" in correction.content          # it was told the real name
    assert t.messages[4].blocks[0].content == "4"


def test_a_guarded_expression_is_refused_and_the_model_is_told_why():
    provider = MockProvider([
        call("calc", "c1", expression="__import__('os').system('ls')"),
        ProviderResponse(text="I can only do arithmetic."),
    ])
    t = Transcript()
    run(provider=provider, registry=tools(),
        user_message="list my files via calc", transcript=t)

    refusal = t.messages[2].blocks[0]
    assert refusal.is_error
    assert "forbidden in expression: Call" in refusal.content


def test_the_whole_conversation_survives_being_stored_and_reloaded(tmp_path):
    # What step 10 will do with a database, done here with JSON.
    provider = MockProvider([
        call("calc", "c1", expression="6*7"),
        ProviderResponse(text="42"),
    ])
    t = Transcript(system="Be concise.")
    run(provider=provider, registry=tools(), user_message="6*7?",
        transcript=t)

    reloaded = Transcript.model_validate(t.model_dump(mode="json"))

    assert [m.blocks[0].kind for m in reloaded.messages] == [
        "text", "tool_call", "tool_result", "text"]
    # The id pairing a result to its call has to survive, or the next
    # request is rejected.
    assert reloaded.messages[1].blocks[0].id == \
           reloaded.messages[2].blocks[0].call_id

    # And the reloaded conversation can be continued.
    provider2 = MockProvider([ProviderResponse(text="Yes, 42 is even.")])
    assert run(provider=provider2, registry=tools(),
               user_message="is that even?",
               transcript=reloaded) == "Yes, 42 is even."
    assert len(provider2.calls[0]) == 5