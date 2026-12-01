from __future__ import annotations

from typing import Any, Callable, Literal
from pydantic import BaseModel, ConfigDict, Field

# What running a tool does to the system
# read: Reads a state, safe to retry
# write: Changes local state (files, database etc.), usually safe to retry
# network: Reaches a service outside the system. Needs egress, retry safety is vendor dependent
# mutate: Changes that are externally visible and irreversible. Do not retry
SideEffect = Literal["read", "write", "network", "mutate"]

class Tool(BaseModel):
    """
    A callable exposed to a model.
    name         -- the stable identifier the model calls by.
    description  -- contract text the MODEL reads. State scope,
                    preconditions and side effects in plain English.
    input_schema -- JSON Schema for the arguments dict.
    run          -- the callable. Takes kwargs matching the schema and
                    returns a string, because a string is all the model
                    can read.
    side_effects -- declared blast radius.

    """
    # frozen: a tool's contract should not change after it is registered.
    model_config = ConfigDict(frozen=True)

    name:str
    description:str
    input_schema:dict[str, Any]
    run:Callable
    side_effects: frozenset[SideEffect] = Field(default_factory=frozenset)

    def schema_for_provider(self) -> dict:
        """
        The schema for the tool that is given to a provider.
        We don't add the callable here because the harness runs the tool not the agent
        """
        return {
            "name": self.name,
            "description":self.description,
            "input_schema":self.input_schema,
        }

    