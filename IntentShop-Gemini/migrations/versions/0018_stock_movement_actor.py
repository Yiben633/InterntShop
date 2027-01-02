"""Record the authenticated actor on administrator stock adjustments."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db021_stock_movement_actor"
down_revision: Union[str, None] = "db016_020_catalog_stock_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "stock_movements",
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_stock_movements_actor_user_id_users",
        "stock_movements",
        "users",
        ["actor_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_stock_movements_actor_user_id",
        "stock_movements",
        ["actor_user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_stock_movements_actor_user_id", table_name="stock_movements")
    op.drop_constraint(
        "fk_stock_movements_actor_user_id_users",
        "stock_movements",
        type_="foreignkey",
    )
    op.drop_column("stock_movements", "actor_user_id")
