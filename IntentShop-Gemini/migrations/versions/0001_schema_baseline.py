"""Empty starting point for schema changes introduced by later DB cards.

Revision ID: db003_baseline
Revises:
Create Date: 2026-12-30
"""

from typing import Sequence, Union

from alembic import op


revision: str = "db003_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # DB-006 and later own application tables. The baseline records the schema
    # starting revision without creating domain objects ahead of their cards.
    pass


def downgrade() -> None:
    pass
