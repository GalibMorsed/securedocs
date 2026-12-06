"""Add a GIN index for English full-text chunk retrieval."""

from typing import Union

from alembic import op


revision: str = "20261206_01"
down_revision: Union[str, None] = "20261120_01"
branch_labels: Union[str, list[str], None] = None
depends_on: Union[str, list[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX document_chunks_content_fts_idx "
        "ON document_chunks USING gin (to_tsvector('english', content))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS document_chunks_content_fts_idx")
