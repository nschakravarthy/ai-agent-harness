# src/harness/mapping.py
"""Database rows ⇄ Transcript, with no database in sight.

This module imports no SQLAlchemy, no FastAPI, nothing from your API. It
moves between a Transcript and plain dicts and row-shaped objects, and that
is all. Two reasons it is worth the discipline:

  * it is testable in milliseconds with SimpleNamespace, no Postgres
  * swapping the store later touches the service, not this file

So `message_to_row` hands back a dict of column values rather than an ORM
object. The caller does `MessageModel(**message_to_row(...))` with whatever
model it owns.
"""
from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter

from harness.messages import Block, Message, Role, TextBlock, Transcript

# Validating a list of blocks out of JSON means validating a discriminated
# union, which Pydantic will not do from a bare model call. A TypeAdapter is
# how you get `Block`'s discriminator applied to loose data. Built once at
# import: constructing one per row is measurably slower.
_BLOCKS = TypeAdapter(list[Block])

#: The primary-key column on the messages table. Named once, used in both
#: directions, so a schema that calls it something else is a one-line change
#: rather than a hunt.
_ID_FIELD = "message_id"

#: Roles as the database spells them, mapped to ours. "agent" is here
#: because an earlier schema used it; dropping the entry would turn old rows
#: into a validation error on load rather than a readable conversation.
_ROLE_FROM_DB: dict[str, Role] = {
    "user": "user",
    "agent": "assistant",
    "assistant": "assistant",
    "system": "system",
}

_ROLE_TO_DB: dict[Role, str] = {
    "user": "user",
    "assistant": "agent",
    "system": "system",
}

# ── reading: rows -> Transcript ──────────────────────────────────────────

def row_to_message(row: Any) -> Message:
    """One row to one Message.

    Reads `row.blocks` when it holds anything, and falls back to the plain
    `row.content` text column when it does not. The fallback is what lets a
    conversation that predates the blocks column still load — as text-only
    history, which is exactly what it was.
    """
    raw = getattr(row, "blocks", None)
    if raw:
        blocks: list[Block] = _BLOCKS.validate_python(raw)
    else:
        blocks = [TextBlock(text=getattr(row, "content", "") or "")]

    # `.value` unwraps a str-backed enum column; a plain string passes
    # through unchanged. The table stores VARCHAR either way, but the ORM
    # hands back whichever the model declares.
    raw_role = getattr(row, "role", "user")
    db_role = getattr(raw_role, "value", raw_role)
    role = _ROLE_FROM_DB.get(db_role)
    if role is None:
        raise ValueError(f"unknown role in row: {db_role!r}")

    kwargs: dict[str, Any] = {"role": role, "blocks": blocks}
    # Keep the stored id and timestamp when the row has them, so a reloaded
    # message is the same message and not a copy with a fresh identity.
    # str() because the column is a UUID and Message.id is a string.
    row_id = getattr(row, _ID_FIELD, None)
    if row_id is not None:
        kwargs["id"] = str(row_id)
    if getattr(row, "created_at", None) is not None:
        kwargs["created_at"] = row.created_at
    return Message(**kwargs)


def rows_to_transcript(rows: list[Any], system: str | None = None
                       ) -> Transcript:
    """The whole stored conversation, in order, ready to hand to run().

    Rows must arrive already sorted — ordering is the query's job, by
    (position, created_at). Sorting here would hide a missing ORDER BY.
    """
    return Transcript(messages=[row_to_message(r) for r in rows],
                      system=system)


# ── writing: Transcript -> rows ──────────────────────────────────────────

def render_content(blocks: list[Block]) -> str:
    """A human-readable string for the plain `content` column.

    The blocks column is the real record. This exists so anything reading
    only `content` — an admin screen, a log, a frontend not yet updated —
    shows something truthful rather than an empty cell.
    """
    parts: list[str] = []
    for block in blocks:
        if block.kind == "text":
            parts.append(block.text)
        elif block.kind == "tool_call":
            parts.append(f"[called {block.name}]")
        elif block.kind == "tool_result":
            prefix = "failed" if block.is_error else "returned"
            parts.append(f"[{prefix}: {block.content[:200]}]")
    return "\n".join(p for p in parts if p)


def message_to_row(message: Message, session_id: Any,
                   position: int) -> dict[str, Any]:
    """Column values for one message. A dict, not an ORM object.

    `position` is passed in rather than derived: the service knows how many
    rows the conversation already had, and created_at cannot order messages
    written inside one transaction — they can share a timestamp to the
    microsecond.
    """
    return {
        _ID_FIELD: message.id,
        "session_id": session_id,
        "role": _ROLE_TO_DB[message.role],
        "content": render_content(message.blocks),
        # mode="json" so datetimes and enums become JSON-safe primitives.
        # The raw model_dump would hand the driver a datetime object inside
        # a JSONB value and fail on insert.
        "blocks": [b.model_dump(mode="json") for b in message.blocks],
        "position": position,
        "created_at": message.created_at,
    }


def new_messages(transcript: Transcript, already_stored: int) -> list[Message]:
    """The messages a run added, and nothing else.

    The loop appends to the transcript it was given, so after a run it holds
    old history plus new turns. Writing all of it would duplicate every
    earlier row. `already_stored` is the row count from before the run.
    """
    if already_stored > len(transcript.messages):
        raise ValueError(
            f"already_stored={already_stored} exceeds transcript length "
            f"{len(transcript.messages)}; the transcript was replaced, not "
            f"appended to"
        )
    return transcript.messages[already_stored:]