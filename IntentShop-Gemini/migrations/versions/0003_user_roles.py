"""Limit user roles to buyer and admin.

Revision ID: db007_user_roles
Revises: db006_users
Create Date: 2026-12-31
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db007_user_roles"
down_revision: Union[str, None] = "db006_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=16), server_default=sa.text("'buyer'"), nullable=False),
    )
    op.create_check_constraint(
        "ck_users_role_allowed", "users", "role IN ('buyer', 'admin')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_role_allowed", "users", type_="check")
    op.drop_column("users", "role")
