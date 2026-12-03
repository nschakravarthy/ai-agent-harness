# api/core/agent.py
"""The harness, configured once for the whole process.

Two deliberate decisions live here, and both are about blast radius.

1. The provider and the registry are built once and cached. Constructing an
   Anthropic client per request opens a new connection pool each time; the
   registry rebuilds the same schemas on every message for nothing.

2. The registry holds `calc` and nothing else. See the comment on it.
"""
from __future__ import annotations

from functools import lru_cache

from harness.providers.anthropic import AnthropicProvider
from harness.tools.registry import ToolRegistry
from harness.tools.std import calc

SYSTEM_PROMPT = (
    "You are a helpful assistant in a chat application. "
    "Be concise. Use the calc tool for any arithmetic rather than "
    "working it out yourself."
)


@lru_cache(maxsize=1)
def get_provider() -> AnthropicProvider:
    """One client for the process. Reads ANTHROPIC_API_KEY from the env."""
    return AnthropicProvider()


@lru_cache(maxsize=1)
def get_registry() -> ToolRegistry:
    """Exactly one tool reaches the internet-facing endpoint.

    `bash` runs a model-chosen string with shell=True. `read_file` and
    `write_file` take any path the model asks for. Behind a login screen
    that is not a sandbox, it is remote code execution with a password on
    the front door: one prompt injection in a message and the model is
    reading your .env.

    They stay available to the harness for local work. They do not go here.
    Adding one back means a real sandbox first.
    """
    return ToolRegistry(tools=[calc])