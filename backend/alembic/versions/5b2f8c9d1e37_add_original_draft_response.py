"""add original_draft_response

Keeps the AI draft in its own column. draft_response holds the final text
(the reviewer's edit replaces it), so the two can be compared later.

Existing rows: the draft is copied only for items that were never reviewed
(pending_human or auto_handled), because their draft_response is still the
AI output. Older reviewed rows are left NULL: the old edit action overwrote
draft_response and did not record that an edit happened, so the original
text cannot be recovered.

Revision ID: 5b2f8c9d1e37
Revises: 223e8e034797
Create Date: 2027-01-01 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5b2f8c9d1e37'
down_revision: Union[str, None] = '223e8e034797'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('items', sa.Column('original_draft_response', sa.Text(), nullable=True))
    op.execute(
        "UPDATE items SET original_draft_response = draft_response "
        "WHERE status IN ('PENDING_HUMAN', 'AUTO_HANDLED')"
    )


def downgrade() -> None:
    op.drop_column('items', 'original_draft_response')
