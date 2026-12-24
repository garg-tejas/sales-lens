"""Track processing status on calls and index transcript lookups

Revision ID: 0002_call_status
Revises: 0001_init
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_call_status"
down_revision = "0001_init"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "calls",
        sa.Column("status", sa.String(length=16), nullable=False, server_default="queued"),
    )
    # Insights are the last thing written, so they mark a finished call. Calls
    # without them were cut short and need an explicit retry.
    op.execute(
        "UPDATE calls SET status = CASE "
        "WHEN EXISTS (SELECT 1 FROM insights WHERE insights.call_id = calls.id) "
        "THEN 'completed' ELSE 'interrupted' END"
    )
    op.create_index(
        "ix_transcripts_call_id_start_time", "transcripts", ["call_id", "start_time"]
    )


def downgrade() -> None:
    op.drop_index("ix_transcripts_call_id_start_time", table_name="transcripts")
    op.drop_column("calls", "status")
