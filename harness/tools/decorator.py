# src/harness/tools/decorator.py
from __future__ import annotations

import inspect
from typing import Any, Callable, get_type_hints

from pydantic import create_model

from harness.tools.base import SideEffect, Tool


def tool(
    name: str | None = None,
    description: str | None = None,
    side_effects: set[SideEffect] | frozenset[SideEffect] = frozenset(),
) -> Callable[[Callable[..., str]], Tool]:
    """Turn a plain function into a Tool.

    The input schema comes from the type hints; the description from the
    docstring. Note the decorator REPLACES the function with a Tool object,
    so after decorating you call `mytool.run(...)`, not `mytool(...)`.

    Parameter types must be resolvable from the defining module's globals.
    Under `from __future__ import annotations` every annotation is a string,
    and a class defined inside a function body cannot be looked up — so
    decorate at module level and keep parameter types there too.
    """

    def wrap(fn: Callable[..., str]) -> Tool:
        actual_name = name or fn.__name__
        actual_description = description or (fn.__doc__ or "").strip()
        if not actual_description:
            # The model reads this before choosing. A tool with no
            # description cannot be chosen well, and the failure would show
            # up as the model picking the wrong tool — a long way from here.
            raise ValueError(f"tool {actual_name!r} has no description")

        return Tool(
            name=actual_name,
            description=actual_description,
            input_schema=_schema_from_signature(fn),
            run=fn,
            side_effects=frozenset(side_effects),
        )

    return wrap


def _schema_from_signature(fn: Callable[..., str]) -> dict[str, Any]:
    """Build a JSON Schema for fn's parameters, by asking Pydantic.

    Build a throwaway model whose fields are the function's parameters, then
    take its schema. That gets enums, nested models, Optional, generics and
    Field constraints right, which a hand-written type-to-schema mapping
    does not.
    """
    signature = inspect.signature(fn)
    # include_extras=True keeps Annotated[...] metadata, so Field(ge=...,
    # description=...) survives. Without it the constraints are silently
    # stripped and the schema looks fine while being weaker than you wrote.
    hints = get_type_hints(fn, include_extras=True)

    fields: dict[str, Any] = {}
    for param_name, param in signature.parameters.items():
        if param_name == "self":
            continue
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue  # *args / **kwargs have no schema
        annotation = hints.get(param_name, str)
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[param_name] = (annotation, default)

    args_model = create_model(f"{fn.__name__}_args", **fields)
    return _strip_titles(args_model.model_json_schema())


def _strip_titles(node: Any) -> Any:
    """Drop Pydantic's generated `title` keys.

    They only restate the field name ("expression" -> "Expression"), and
    every tool schema is re-sent on every single turn, so the tokens add up.
    """
    if isinstance(node, dict):
        node.pop("title", None)
        for value in node.values():
            _strip_titles(value)
    elif isinstance(node, list):
        for value in node:
            _strip_titles(value)
    return node