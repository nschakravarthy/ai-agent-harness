# src/harness/tools/std.py
from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from typing import Annotated

from pydantic import Field

from harness.tools.decorator import tool

#: Node types allowed inside a calc expression. Anything else — a call, a
#: name, an attribute, a subscript, a comprehension, an import — fails
#: validation before anything is evaluated.
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
    ast.operator, ast.unaryop, ast.Load,
)


@tool(side_effects={"read"})
def calc(expression: str) -> str:
    """Evaluate a Python arithmetic expression.

    Accepts: + - * / // % ** , parentheses, and integer or float literals.
    Rejects: function calls, imports, attribute access, subscripts,
    comprehensions, and variable names.
    Side effects: none. Safe to call twice.
    """
    tree = ast.parse(expression, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"forbidden in expression: {type(node).__name__}")
    return str(eval(compile(tree, "<expr>", mode="eval"),
                    {"__builtins__": {}}, {}))


@tool(side_effects={"read"})
def read_file(path: str) -> str:
    """Read a UTF-8 text file and return its whole contents.

    path: a relative or absolute filesystem path.
    Side effects: reads the filesystem. Writes nothing.
    Fails if the file does not exist or is not valid UTF-8.
    """
    return Path(path).read_text(encoding="utf-8")


@tool(side_effects={"write"})
def write_file(path: str, content: str) -> str:
    """Write content to a file, replacing anything already there.

    path: a relative or absolute filesystem path. The file is CREATED if
    missing and OVERWRITTEN if not — its previous contents are lost.
    content: the complete new contents of the file.
    Side effects: writes to the filesystem. To add to a file rather than
    replace it, read it first and write back the combined text.
    """
    Path(path).write_text(content, encoding="utf-8")
    return f"wrote {len(content)} bytes to {path}"


@tool(side_effects={"read", "write", "network", "mutate"})
def bash(
    command: str,
    timeout_seconds: Annotated[int, Field(ge=1, le=300)] = 30,
) -> str:
    """Run a shell command in the current working directory.

    command: a single shell command line.
    timeout_seconds: how long to allow, 1 to 300. Default 30.
    Side effects: depends entirely on the command — it may read or write
    files, make network calls, or delete things. Prefer a more specific
    tool when one exists.
    Returns the exit code with stdout and stderr.
    """
    result = subprocess.run(command, shell=True, capture_output=True,
                            text=True, timeout=min(int(timeout_seconds), 300))
    return (f"exit={result.returncode}\n"
            f"---stdout---\n{result.stdout}\n"
            f"---stderr---\n{result.stderr}")