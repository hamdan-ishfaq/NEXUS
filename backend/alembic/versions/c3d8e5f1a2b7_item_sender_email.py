"""items.sender_email and the index for the customer history lookup

The Gmail save and get_sender_history used this column, but no migration created it.
IF NOT EXISTS: some databases already have a hand-made copy, which may hold whole
From headers; those are cut down to the lower-case address.

Revision ID: c3d8e5f1a2b7
Revises: b7c1a9d4e2f0
"""
from typing import Sequence, Union

from alembic import op

revision: str = "c3d8e5f1a2b7"
down_revision: Union[str, None] = "b7c1a9d4e2f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS sender_email VARCHAR(320)")
    op.execute("""
        UPDATE items
        SET sender_email = lower(trim(coalesce(
            substring(sender_email from '<([^<>]*)>[[:space:]]*$'), sender_email)))
        WHERE sender_email IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_items_business_sender
        ON items (business_id, lower(sender_email), created_at)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_items_business_sender")
    op.execute("ALTER TABLE items DROP COLUMN IF EXISTS sender_email")
