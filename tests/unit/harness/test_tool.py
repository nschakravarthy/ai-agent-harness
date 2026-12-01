"""tools/base.py — what a tool is."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from harness.tools.base import Tool

SCHEMA = {"type": "object",
          "properties": {"s": {"type": "string"}},
          "required": ["s"]}


def echo(s: str) -> str:
    return s


def make(**overrides: object) -> Tool:
    fields: dict = {"name": "echo", "description": "Return the input unchanged.",
                    "input_schema": SCHEMA, "run": echo}
    fields.update(overrides)
    return Tool(**fields)


def test_the_callable_is_invoked_with_keyword_arguments():
    # The model sends an arguments dict, so dispatch is always **kwargs.
    assert make().run(s="hi") == "hi"


def test_a_tool_declaring_no_effects_is_legal():
    assert make().side_effects == frozenset()


def test_effects_are_coerced_from_an_ordinary_set():
    assert make(side_effects={"read", "network"}) == make(
        side_effects=frozenset({"read", "network"}))


def test_the_schema_handed_to_a_provider_leaves_out_the_code():
    # A provider gets the contract, never the callable.
    schema = make(side_effects={"read"}).schema_for_provider()
    assert set(schema) == {"name", "description", "input_schema"}
    assert schema["input_schema"] == SCHEMA


def test_a_tool_cannot_be_edited():
    with pytest.raises(ValidationError):
        make().name = "something-else"


def test_declared_effects_cannot_be_widened_in_place():
    # frozen=True protects the field, not its contents — so a plain `set`
    # would still allow tool.side_effects.add("mutate") after the fact.
    t = make(side_effects={"read"})
    assert not hasattr(t.side_effects, "add")


def test_a_misspelled_effect_is_rejected_at_definition_time():
    # A bad tag as a plain string would pass here and then make the future
    # permission gate silently never match — a gate that fails open.
    with pytest.raises(ValidationError, match="literal_error"):
        make(side_effects={"reads"})


def test_something_that_is_not_callable_is_rejected():
    with pytest.raises(ValidationError, match="callable"):
        make(run="not callable")


def test_a_tool_needs_a_description():
    # The model reads this before choosing. A tool without one cannot be
    # chosen well, so the field is required rather than defaulted.
    with pytest.raises(ValidationError):
        Tool(name="echo", input_schema=SCHEMA, run=echo)