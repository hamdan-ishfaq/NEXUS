"""Delete an item's traces together with its business

Revision ID: a91d4c7e2f35
Revises: f6a7c3e9b254
"""
from alembic import op

revision = "a91d4c7e2f35"
down_revision = "f6a7c3e9b254"
branch_labels = None
depends_on = None

NAME = "agent_traces_business_id_fkey"


def _replace(ondelete):
    op.drop_constraint(NAME, "agent_traces", type_="foreignkey")
    op.create_foreign_key(NAME, "agent_traces", "businesses", ["business_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    _replace("CASCADE")


def downgrade() -> None:
    _replace(None)
