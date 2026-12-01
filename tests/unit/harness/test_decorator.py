"""tools/decorator.py — @tool, and the schema it infers."""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Optional

import pytest
from pydantic import BaseModel, Field

from harness.tools.base import Tool
from harness.tools.decorator import tool


# Parameter types must live at module level. With `from __future__ import
# annotations` every annotation is a string, and get_type_hints resolves it
# against module globals — a class defined inside a function body is not
# there, so resolution fails at decoration time.

class Unit(str, Enum):
    celsius = "celsius"
    fahrenheit = "fahrenheit"


class Point(BaseModel):
    lat: float
    lon: float


# ── what the decorator produces ──────────────────────────────────────────

def test_the_decorator_replaces_the_function_with_a_tool():
    @tool()
    def greet(name: str) -> str:
        """Greet someone."""
        return f"hello {name}"

    # `greet` is no longer callable — the callable moved to .run
    assert isinstance(greet, Tool)
    assert not callable(greet)
    assert greet.run(name="Srini") == "hello Srini"


def test_the_name_comes_from_the_function():
    @tool()
    def read_file(path: str) -> str:
        """Read a file."""
        return ""

    assert read_file.name == "read_file"


def test_an_explicit_name_wins():
    @tool(name="fs_read")
    def read_file(path: str) -> str:
        """Read a file."""
        return ""

    assert read_file.name == "fs_read"


def test_the_description_comes_from_the_docstring_and_is_stripped():
    @tool()
    def greet(name: str) -> str:
        """
        Greet someone.
        """
        return ""

    assert greet.description == "Greet someone."


def test_a_tool_with_no_docstring_is_refused_at_import_time():
    # Better to fail here than to ship a tool the model cannot choose well.
    with pytest.raises(ValueError, match="has no description"):
        @tool()
        def undocumented(x: str) -> str:
            return x


def test_side_effects_are_passed_through():
    @tool(side_effects={"read", "network"})
    def fetch(url: str) -> str:
        """Fetch a URL."""
        return ""

    assert fetch.side_effects == frozenset({"read", "network"})


# ── the inferred schema ──────────────────────────────────────────────────

def test_a_parameter_with_no_default_is_required():
    @tool()
    def greet(name: str, times: int = 1) -> str:
        """Greet someone."""
        return ""

    assert greet.input_schema["required"] == ["name"]
    assert greet.input_schema["properties"]["times"]["default"] == 1


def test_basic_types_map_to_json_schema_types():
    @tool()
    def every(s: str, i: int, f: float, b: bool) -> str:
        """One of each."""
        return ""

    kinds = {k: v["type"] for k, v in every.input_schema["properties"].items()}
    assert kinds == {"s": "string", "i": "integer",
                     "f": "number", "b": "boolean"}


def test_generated_titles_are_stripped_out():
    # Pydantic adds title: "Name" for a field called `name`. It restates the
    # key and every schema is re-sent on every turn, so it is dead weight.
    @tool()
    def greet(name: str) -> str:
        """Greet someone."""
        return ""

    assert "title" not in greet.input_schema
    assert "title" not in greet.input_schema["properties"]["name"]


def test_a_tool_with_no_parameters_gets_an_empty_object_schema():
    @tool()
    def now() -> str:
        """The current time."""
        return ""

    assert now.input_schema["type"] == "object"
    assert now.input_schema.get("properties", {}) == {}


def test_star_args_and_kwargs_are_skipped():
    # They have no schema to express, so they are left out rather than
    # guessed at.
    @tool()
    def loose(path: str, *args: object, **kwargs: object) -> str:
        """Takes anything."""
        return ""

    assert set(loose.input_schema["properties"]) == {"path"}


# ── the cases a hand-written type mapping gets wrong ─────────────────────

def test_a_nested_generic_is_described_correctly():
    @tool()
    def rows(data: list[dict[str, int]]) -> str:
        """Takes rows."""
        return ""

    assert rows.input_schema["properties"]["data"] == {
        "type": "array",
        "items": {"type": "object",
                  "additionalProperties": {"type": "integer"}},
    }


def test_an_enum_becomes_a_schema_enum():
    @tool()
    def convert(unit: Unit) -> str:
        """Convert."""
        return ""

    assert convert.input_schema["$defs"]["Unit"]["enum"] == [
        "celsius", "fahrenheit"]


def test_a_nested_model_becomes_a_reference_and_a_definition():
    @tool()
    def locate(where: Point) -> str:
        """Locate."""
        return ""

    assert locate.input_schema["properties"]["where"]["$ref"] == "#/$defs/Point"
    assert locate.input_schema["$defs"]["Point"]["required"] == ["lat", "lon"]


def test_optional_becomes_a_nullable_union():
    @tool()
    def maybe(note: Optional[str] = None) -> str:
        """Optional note."""
        return ""

    assert maybe.input_schema["properties"]["note"]["anyOf"] == [
        {"type": "string"}, {"type": "null"}]


def test_field_constraints_survive_into_the_schema():
    # get_type_hints strips Annotated metadata unless include_extras=True.
    # Without it this passes silently with no bounds at all.
    @tool()
    def paged(
        limit: Annotated[int, Field(ge=1, le=100,
                                    description="Max rows")] = 10,
    ) -> str:
        """Paged."""
        return ""

    limit = paged.input_schema["properties"]["limit"]
    assert limit["minimum"] == 1
    assert limit["maximum"] == 100
    assert limit["description"] == "Max rows"


def test_a_type_that_cannot_be_resolved_fails_at_decoration_time():
    # A class defined inside a function is not in module globals, so the
    # annotation string cannot be resolved. Failing here is right: the
    # alternative is a tool whose schema silently does not match its code.
    class Local(BaseModel):
        x: int

    with pytest.raises(NameError):
        @tool()
        def takes_local(arg: Local) -> str:
            """Takes a locally-defined type."""
            return ""