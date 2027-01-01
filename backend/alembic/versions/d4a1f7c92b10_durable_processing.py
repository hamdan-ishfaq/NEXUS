"""durable processing: intake IDs, worker leases, progress events, outbox

Revision ID: d4a1f7c92b10
Revises: c3d8e5f1a2b7
Create Date: 2027-01-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d4a1f7c92b10"
down_revision = "c3d8e5f1a2b7"
branch_labels = None
depends_on = None

TIMESTAMP = sa.TIMESTAMP(timezone=True)
UUID = postgresql.UUID(as_uuid=True)

ITEM_COLUMNS = [
    sa.Column("external_id", sa.String(512)),
    sa.Column("source", sa.String(30)),
    sa.Column("subject", sa.String(500)),
    sa.Column("reply_to_message_id", sa.String(500)),
    sa.Column("auto_reply_allowed", sa.Boolean, nullable=False, server_default="true"),
    sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
    sa.Column("lease_token", UUID),
    sa.Column("lease_expires_at", TIMESTAMP),
    sa.Column("next_attempt_at", TIMESTAMP),
    sa.Column("queued_at", TIMESTAMP),
    sa.Column("processing_error", sa.Text),
    sa.Column("resume_pending", sa.Boolean, nullable=False, server_default="false"),
]


def upgrade() -> None:
    # Labels are the enum member names, like the existing ones.
    op.execute("ALTER TYPE itemstatus ADD VALUE IF NOT EXISTS 'FAILED'")
    for column in ITEM_COLUMNS:
        op.add_column("items", column.copy())
    op.create_index(
        "uq_items_business_external", "items", ["business_id", "external_id"], unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_table(
        "item_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("item_id", UUID, sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event", sa.String(30), nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_item_events_item", "item_events", ["item_id", "id"])
    op.create_table(
        "outbox",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("item_id", UUID, sa.ForeignKey("items.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("to_address", sa.String(320)),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("in_reply_to", sa.String(500)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("lease_token", UUID),
        sa.Column("lease_expires_at", TIMESTAMP),
        sa.Column("next_attempt_at", TIMESTAMP, nullable=False, server_default=sa.func.now()),
        sa.Column("last_error", sa.Text),
        sa.Column("resolved_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("created_at", TIMESTAMP, nullable=False, server_default=sa.func.now()),
        sa.Column("sent_at", TIMESTAMP),
    )
    op.create_index("ix_outbox_status", "outbox", ["status", "next_attempt_at"])
    # The LangGraph checkpoint tables are created by the checkpointer itself
    # (PostgresSaver.setup), see src/services/processing.py.


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value, so 'FAILED' stays.
    op.execute("UPDATE items SET status = 'PENDING_HUMAN' WHERE status = 'FAILED'")
    op.drop_table("outbox")
    op.drop_table("item_events")
    op.drop_index("uq_items_business_external", table_name="items")
    for column in reversed(ITEM_COLUMNS):
        op.drop_column("items", column.name)
