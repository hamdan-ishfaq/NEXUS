"""share_tokens table

The share router used this table, but no migration created it.
IF NOT EXISTS: some databases already have a hand-made copy.

Revision ID: b7c1a9d4e2f0
Revises: 5b2f8c9d1e37
"""
from typing import Sequence, Union

from alembic import op

revision: str = "b7c1a9d4e2f0"
down_revision: Union[str, None] = "5b2f8c9d1e37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS share_tokens (
            id          UUID PRIMARY KEY,
            business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            token       VARCHAR(100) NOT NULL UNIQUE,
            label       VARCHAR(255) NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at  TIMESTAMPTZ,
            is_active   BOOLEAN NOT NULL DEFAULT TRUE
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS share_tokens")
