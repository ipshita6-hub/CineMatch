"""Track cold-start fold-in state on user_embeddings.

The fold-in moved off the request path onto a background worker, so a row now
exists from the moment a fit is queued - before there are any vectors to store.
That means `vectors` has to be nullable, and the row needs to say what stage the
fit is at so the UI can poll for it and so a fit orphaned by a restart can be
picked up again.

Every change is additive or a constraint relaxation, so a briefly overlapping
old process keeps working during a deploy.

Revision ID: b7a2f4c91d30
Revises: c118e19087e2
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7a2f4c91d30"
down_revision: str | Sequence[str] | None = "c118e19087e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("user_embeddings", "vectors",
                    existing_type=sa.Text(), nullable=True)
    # Existing rows all have vectors, so "ready" is the correct backfill.
    op.add_column("user_embeddings",
                  sa.Column("fit_status", sa.String(length=16), nullable=False,
                            server_default="ready"))
    op.add_column("user_embeddings", sa.Column("fit_error", sa.Text(), nullable=True))
    op.add_column("user_embeddings",
                  sa.Column("fit_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("user_embeddings",
                  sa.Column("fit_started_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("user_embeddings", "fit_started_at")
    op.drop_column("user_embeddings", "fit_requested_at")
    op.drop_column("user_embeddings", "fit_error")
    op.drop_column("user_embeddings", "fit_status")
    op.execute("DELETE FROM user_embeddings WHERE vectors IS NULL")
    op.alter_column("user_embeddings", "vectors",
                    existing_type=sa.Text(), nullable=False)
