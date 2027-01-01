"""Add optimistic row version and update timestamp to products.

Revision ID: db014_product_versioning
Revises: db013_product_price_active
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db014_product_versioning"
down_revision: Union[str, None] = "db013_product_price_active"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "products",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_check_constraint(
        "ck_products_version_positive", "products", "version >= 1"
    )


def downgrade() -> None:
    op.drop_constraint("ck_products_version_positive", "products", type_="check")
    op.drop_column("products", "updated_at")
    op.drop_column("products", "version")
