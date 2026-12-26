"""Trigram index for searching transcript text

Revision ID: 0003_transcript_search
Revises: 0002_call_status
"""

from alembic import op

revision = "0003_transcript_search"
down_revision = "0002_call_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # CONCURRENTLY, so a deployed database keeps taking writes while the index builds.
    with op.get_context().autocommit_block():
        # A concurrent build that failed leaves an invalid index behind; clear it first.
        op.drop_index("ix_transcripts_text_trgm", if_exists=True, postgresql_concurrently=True)
        op.create_index(
            "ix_transcripts_text_trgm",
            "transcripts",
            ["text"],
            postgresql_using="gin",
            postgresql_ops={"text": "gin_trgm_ops"},
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    op.drop_index("ix_transcripts_text_trgm", table_name="transcripts")
