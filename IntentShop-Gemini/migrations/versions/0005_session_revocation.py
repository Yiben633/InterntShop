"""Add session revocation state and active-session lookup index.

Revision ID: db009_session_revocation
Revises: db008_sessions
Create Date: 2026-12-31
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db009_session_revocation"
down_revision: Union[str, None] = "db008_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_sessions_active_user_expiry",
        "sessions",
        ["user_id", "expires_at"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_sessions_active_user_expiry", table_name="sessions")
    op.drop_column("sessions", "revoked_at")
