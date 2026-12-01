"""tools/registry.py — dispatch by name, and the promise never to raise."""
from __future__ import annotations

import pytest

from harness.messages import ToolResult
from harness.tools.decorator import tool
from harness.tools.registry import ToolRegistry


@tool(side_effects={"read"})
def greet(name: str) -> str:
    """Greet someone by name."""
    return f"hello {name}"


@tool(side_effects={"read"})
def divide(a: int, b: int) -> str:
    """Divide a by b."""
    return str(a / b)


def registry() -> ToolRegistry:
    return ToolRegistry(tools=[greet, divide])


# ── holding tools ────────────────────────────────────────────────────────

def test_tools_are_registered_under_their_own_names():
    assert sorted(registry().tools) == ["divide", "greet"]


def test_a_duplicate_name_is_refused():
    # Otherwise one tool silently shadows another and the model is offered
    # the same name twice.
    r = registry()
    with pytest.raises(ValueError, match="duplicate tool name"):
        r.add(greet)


def test_an_empty_registry_is_legal():
    assert ToolRegistry().schemas() == []


def test_schemas_carry_the_contract_and_not_the_code():
    schemas = registry().schemas()
    assert {s["name"] for s in schemas} == {"greet", "divide"}
    assert all(set(s) == {"name", "description", "input_schema"}
               for s in schemas)


# ── the happy path ───────────────────────────────────────────────────────

def test_a_valid_call_returns_the_tool_output():
    result = registry().dispatch("greet", {"name": "Srini"}, "c1")
    assert isinstance(result, ToolResult)
    assert result.content == "hello Srini"
    assert not result.is_error


def test_the_call_id_is_echoed_back_untouched():
    # This is what ties the result to the call the model made. Lose it and
    # the next request is rejected.
    assert registry().dispatch("greet", {"name": "x"}, "toolu_01A").call_id \
        == "toolu_01A"


# ── every failure is a result, not an exception ──────────────────────────

def test_an_unknown_tool_comes_back_as_an_error_result():
    result = registry().dispatch("greeting", {}, "c1")
    assert result.is_error
    assert "unknown tool: greeting" in result.content


def test_an_unknown_tool_error_names_what_is_available():
    # A free correction signal: the model can fix this on the next turn
    # instead of guessing.
    content = registry().dispatch("greeting", {}, "c1").content
    assert "divide" in content and "greet" in content


def test_a_misnamed_argument_comes_back_as_an_error_result():
    result = registry().dispatch("greet", {"nmae": "Srini"}, "c1")
    assert result.is_error
    assert "argument error for greet" in result.content


def test_a_missing_argument_comes_back_as_an_error_result():
    result = registry().dispatch("greet", {}, "c1")
    assert result.is_error
    assert "argument error" in result.content


def test_an_exception_inside_a_tool_comes_back_as_an_error_result():
    result = registry().dispatch("divide", {"a": 1, "b": 0}, "c1")
    assert result.is_error
    assert "ZeroDivisionError" in result.content


def test_the_exception_type_is_reported_not_just_the_message():
    # "ZeroDivisionError" tells the model more about what to change than
    # "division by zero" does.
    content = registry().dispatch("divide", {"a": 1, "b": 0}, "c1").content
    assert content.startswith("divide raised ZeroDivisionError")


def test_nothing_dispatch_does_ever_raises():
    r = registry()
    for name, args in [("greet", {"name": "x"}),       # fine
                       ("nope", {}),                   # no such tool
                       ("greet", {"wrong": 1}),        # bad argument
                       ("greet", {}),                  # missing argument
                       ("divide", {"a": 1, "b": 0})]:  # tool blows up
        assert isinstance(r.dispatch(name, args, "c1"), ToolResult)


def test_an_error_result_still_carries_its_call_id():
    # Even a failure has to be matched back to the call that caused it.
    assert registry().dispatch("nope", {}, "c9").call_id == "c9"