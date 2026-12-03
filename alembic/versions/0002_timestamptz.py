"""timestamps to timestamptz

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04

Every created_at / updated_at moves from TIMESTAMP WITHOUT TIME ZONE to
TIMESTAMPTZ. The existing values were written with datetime.utcnow, so they
are UTC; the USING clause says so explicitly. Without it Postgres would read
them in the server's TimeZone setting, which is only right by luck.
"""
from typing import Sequence, Union

from alembic import op

revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("user", "session", "message")
_COLUMNS = ("created_at", "updated_at")


def upgrade() -> None:
    for table in _TABLES:
        for column in _COLUMNS:
            op.execute(
                f'ALTER TABLE "{table}" ALTER COLUMN {column} '
                f"TYPE TIMESTAMPTZ USING {column} AT TIME ZONE 'UTC'"
            )


def downgrade() -> None:
    for table in _TABLES:
        for column in _COLUMNS:
            op.execute(
                f'ALTER TABLE "{table}" ALTER COLUMN {column} '
                f"TYPE TIMESTAMP USING {column} AT TIME ZONE 'UTC'"
            )
