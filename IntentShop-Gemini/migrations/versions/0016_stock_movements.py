"""Create the reasoned, idempotent stock movement ledger.

Revision ID: db020_stock_movements
Revises: db019_product_inventory
Create Date: 2027-01-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db020_stock_movements"
down_revision: Union[str, None] = "db019_product_inventory"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Uuid(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_item_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("movement_type", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("operation_key", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name="fk_stock_movements_product_id_products",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stock_movements"),
        sa.UniqueConstraint(
            "operation_key", name="uq_stock_movements_operation_key"
        ),
        sa.UniqueConstraint(
            "order_item_id",
            "movement_type",
            name="uq_stock_movements_order_item_type",
        ),
        sa.CheckConstraint("delta <> 0", name="ck_stock_movements_delta_nonzero"),
        sa.CheckConstraint(
            "length(trim(movement_type)) > 0",
            name="ck_stock_movements_type_nonblank",
        ),
        sa.CheckConstraint(
            "length(trim(reason)) > 0", name="ck_stock_movements_reason_nonblank"
        ),
        sa.CheckConstraint(
            "length(trim(operation_key)) > 0",
            name="ck_stock_movements_operation_key_nonblank",
        ),
    )


def downgrade() -> None:
    op.drop_table("stock_movements")
