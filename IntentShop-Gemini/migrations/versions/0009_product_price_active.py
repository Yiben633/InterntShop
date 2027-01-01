"""Add nonnegative VND price and a safe selling flag to products.

Revision ID: db013_product_price_active
Revises: db012_products
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db013_product_price_active"
down_revision: Union[str, None] = "db012_products"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("price_vnd", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "products",
        sa.Column("active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        "ck_products_price_vnd_nonnegative", "products", "price_vnd >= 0"
    )
    op.create_check_constraint(
        "ck_products_active_requires_positive_price",
        "products",
        "NOT active OR price_vnd > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_products_active_requires_positive_price", "products", type_="check"
    )
    op.drop_constraint("ck_products_price_vnd_nonnegative", "products", type_="check")
    op.drop_column("products", "active")
    op.drop_column("products", "price_vnd")
