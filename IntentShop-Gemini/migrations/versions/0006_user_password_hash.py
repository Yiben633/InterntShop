"""Store an Argon2 password hash for accounts created by the API.

Revision ID: db010_user_password_hash
Revises: db009_session_revocation
Create Date: 2026-12-31
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db010_user_password_hash"
down_revision: Union[str, None] = "db009_session_revocation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Keep pre-existing seeded identities intact; only new account registration sets a hash.
    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "password_hash")
