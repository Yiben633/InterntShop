"""Add a one-to-one nonnegative inventory balance per product.

Revision ID: db019_product_inventory
Revises: db018_explicit_ports
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db019_product_inventory"
down_revision: Union[str, None] = "db018_explicit_ports"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "inventory",
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("stock", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name="fk_inventory_product_id_products",
        ),
        sa.PrimaryKeyConstraint("product_id", name="pk_inventory"),
        sa.CheckConstraint("stock >= 0", name="ck_inventory_stock_nonnegative"),
        sa.CheckConstraint("version >= 1", name="ck_inventory_version_positive"),
    )


def downgrade() -> None:
    op.drop_table("inventory")
