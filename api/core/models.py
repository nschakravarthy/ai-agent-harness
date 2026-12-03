import uuid as uuid_pkg
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlalchemy import DateTime
from sqlmodel import Field, SQLModel

class HealthCheck(BaseModel):
   name: str
   version: str
   description: str

class UUIDModel(SQLModel):
   uuid: uuid_pkg.UUID = Field(
       default_factory=uuid_pkg.uuid4,
       primary_key=True,
       index=True,
       nullable=False
   )


def _utcnow() -> datetime:
   return datetime.now(timezone.utc)


class TimestampModel(SQLModel):
   # TIMESTAMPTZ, holding aware UTC - the same kind of value the harness
   # stamps on its messages, so they go straight into the column.
   # sa_type rather than sa_column: a Column object on a mixin would be
   # shared by every table that inherits it. The ignores: SQLModel types
   # sa_type as a class, but an instance is passed straight to Column, which
   # takes either - and only an instance can carry timezone=True.
   created_at: datetime = Field(
       default_factory=_utcnow,
       sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
       nullable=False
   )

   updated_at: datetime = Field(
       default_factory=_utcnow,
       sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
       nullable=False
   )