import uuid as uuid_pkg
from enum import Enum
from typing import Any

from sqlalchemy import Column, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from api.core.models import TimestampModel

class Session(TimestampModel, table = True):
    session_id: uuid_pkg.UUID = Field(
       default_factory=uuid_pkg.uuid4,
       primary_key=True,
       index=True,
       nullable=False
   )
    user_uuid: uuid_pkg.UUID = Field(
       foreign_key="user.uuid",
       index=True,
       nullable=False
   )


class MessageRole(str, Enum):
    user = "user"
    system = "system"
    # The harness spells the model's role "assistant", which is also what both
    # provider APIs use. `agent` is the older spelling; rows still carry it, so
    # it stays readable but nothing new is written with it.
    agent = "agent"
    assistant = "assistant"


class Message(TimestampModel, table = True):
    message_id: uuid_pkg.UUID = Field(
       default_factory=uuid_pkg.uuid4,
       primary_key=True,
       index=True,
       nullable=False
   )
    session_id: uuid_pkg.UUID = Field(
       foreign_key="session.session_id",
       index=True,
       nullable=False
   )
    # Position within the session, from 0. Transcript order is load-bearing:
    # a tool_result must follow its tool_use, or the next request is rejected.
    # created_at cannot be trusted for this — several messages are written in
    # one run and can tie — so the order is stored explicitly.
    position: int = Field(default=0, nullable=False, index=True)
    # A rendering for display. `blocks` is what gets replayed to the model.
    content: str = Field(nullable=False)
    # Stored as VARCHAR (not a native PG enum); MessageRole validates the value.
    role: MessageRole = Field(sa_column=Column(String, nullable=False))
    # The harness blocks, as `Block.model_dump(mode="json")`. A flat string
    # cannot hold a tool call or a tool result, so this is the source of truth
    # for replay; empty on rows written before the column existed.
    blocks: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False,
                         server_default=text("'[]'::jsonb")),
    )