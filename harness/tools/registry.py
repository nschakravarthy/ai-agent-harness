# src/harness/tools/registry.py
from __future__ import annotations

from typing import Any

from harness.messages import ToolResult
from harness.tools.base import Tool


class ToolRegistry:
    """Holds tools, renders their schemas, and dispatches calls by name.

    Deliberately narrow. It does not yet check arguments against the schema,
    notice a model repeating itself, ask permission, or measure cost — but
    it is the single place all of those will plug into, which is why it is
    worth having even though a dict would work today.

    Not a Pydantic model: it holds live callables and mutable state and does
    work, rather than being data that crosses a boundary.
    """

    def __init__(self, tools: list[Tool] | None = None) -> None:
        self.tools: dict[str, Tool] = {}
        for t in tools or []:
            self.add(t)

    def add(self, tool: Tool) -> None:
        # A duplicate name means one tool silently shadows another, and the
        # model would get two identical entries in its tool list.
        if tool.name in self.tools:
            raise ValueError(f"duplicate tool name: {tool.name}")
        self.tools[tool.name] = tool

    def schemas(self) -> list[dict]:
        """What the provider is told about every registered tool."""
        return [t.schema_for_provider() for t in self.tools.values()]

    def dispatch(self, name: str, args: dict[str, Any],
                 call_id: str) -> ToolResult:
        """Run one tool call. Never raises.

        Every failure comes back as a ToolResult the model reads on its next
        turn and can correct. An exception here would end the run instead,
        throwing away a conversation over a recoverable mistake.
        """
        if name not in self.tools:
            # Naming what exists is a free correction signal. Without it the
            # model has nothing to go on and burns a turn guessing.
            return ToolResult(
                call_id=call_id,
                content=(f"unknown tool: {name}. "
                         f"available: {sorted(self.tools)}"),
                is_error=True,
            )

        tool = self.tools[name]
        try:
            content = tool.run(**args)
        except TypeError as e:
            # Wrong or missing argument names. Python raises before the body
            # runs, so nothing happened and the model can simply retry.
            return ToolResult(call_id=call_id, is_error=True,
                              content=f"argument error for {name}: {e}")
        except Exception as e:
            # The tool itself failed. Report the type as well as the message:
            # "ZeroDivisionError" tells the model more than "division by zero".
            return ToolResult(call_id=call_id, is_error=True,
                              content=f"{name} raised {type(e).__name__}: {e}")

        return ToolResult(call_id=call_id, content=content)