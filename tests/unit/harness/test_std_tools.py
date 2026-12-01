"""tools/std.py — the four tools the harness ships with."""
from __future__ import annotations

import pytest

from harness.tools.base import Tool
from harness.tools.registry import ToolRegistry
from harness.tools.std import bash, calc, read_file, write_file


def registry() -> ToolRegistry:
    return ToolRegistry(tools=[calc, read_file, write_file, bash])


# ── calc: arithmetic only ────────────────────────────────────────────────

@pytest.mark.parametrize("expression,expected", [
    ("17*23-100", "291"),
    ("2 ** 10", "1024"),
    ("(1+2)*3/4", "2.25"),
    ("-5 % 3", "1"),
    ("7 // 2", "3"),
])
def test_calc_evaluates_arithmetic(expression: str, expected: str):
    assert calc.run(expression=expression) == expected


@pytest.mark.parametrize("expression,forbidden", [
    ("__import__('os').system('ls')", "Call"),
    ('open("/etc/passwd").read()', "Call"),
    ("[x for x in range(10)]", "ListComp"),
    ("x + 1", "Name"),
    ("(1).__class__", "Attribute"),
    ("[1, 2][0]", "Subscript"),   # walk is breadth-first: Subscript before List
])
def test_calc_refuses_anything_that_is_not_arithmetic(expression: str,
                                                      forbidden: str):
    # The model chooses this string, so the guard runs on the parse tree
    # BEFORE anything is evaluated.
    with pytest.raises(ValueError, match=f"forbidden.*{forbidden}"):
        calc.run(expression=expression)


def test_a_rejected_expression_reaches_the_model_as_an_error_result():
    result = registry().dispatch(
        "calc", {"expression": "__import__('os')"}, "c1")
    assert result.is_error
    assert "forbidden in expression: Call" in result.content


def test_calc_declares_no_write_or_network_effects():
    assert calc.side_effects == frozenset({"read"})


# ── read_file and write_file ─────────────────────────────────────────────

def test_write_then_read_round_trips(tmp_path):
    target = tmp_path / "note.txt"
    written = write_file.run(path=str(target), content="hello world")
    assert "11 bytes" in written
    assert read_file.run(path=str(target)) == "hello world"


def test_write_file_replaces_rather_than_appends(tmp_path):
    # The docstring promises this, so it is worth pinning.
    target = tmp_path / "note.txt"
    write_file.run(path=str(target), content="first")
    write_file.run(path=str(target), content="second")
    assert read_file.run(path=str(target)) == "second"


def test_reading_a_missing_file_becomes_an_error_result(tmp_path):
    result = registry().dispatch(
        "read_file", {"path": str(tmp_path / "nope.txt")}, "c1")
    assert result.is_error
    assert "FileNotFoundError" in result.content


def test_the_file_tools_declare_the_right_effects():
    assert read_file.side_effects == frozenset({"read"})
    assert write_file.side_effects == frozenset({"write"})


# ── bash ─────────────────────────────────────────────────────────────────

def test_bash_reports_stdout_and_the_exit_code():
    out = bash.run(command="echo hello")
    assert "exit=0" in out
    assert "hello" in out


def test_bash_reports_a_failure_rather_than_raising():
    # A non-zero exit is information for the model, not an exception.
    out = bash.run(command="exit 3")
    assert "exit=3" in out


def test_bash_separates_stdout_from_stderr():
    out = bash.run(command="echo out; echo err >&2")
    assert "---stdout---\nout" in out
    assert "---stderr---\nerr" in out


def test_the_timeout_is_bounded_in_the_schema():
    # The schema says what is allowed; the function also clamps it, because
    # a model can send 999999 and the schema will not stop it.
    bounds = bash.input_schema["properties"]["timeout_seconds"]
    assert bounds["minimum"] == 1
    assert bounds["maximum"] == 300
    assert bounds["default"] == 30


def test_bash_declares_every_effect():
    # An honest tag: what it does depends on the command, not the tool.
    assert bash.side_effects == frozenset(
        {"read", "write", "network", "mutate"})


# ── all four, as a set ───────────────────────────────────────────────────

def test_all_four_are_tools_with_descriptions():
    for t in (calc, read_file, write_file, bash):
        assert isinstance(t, Tool)
        assert len(t.description) > 40      # a real contract, not a label


def test_they_register_together_without_clashing():
    assert sorted(registry().tools) == ["bash", "calc", "read_file",
                                        "write_file"]