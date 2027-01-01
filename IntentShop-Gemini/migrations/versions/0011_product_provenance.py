"""Separate product source provenance from its synthetic label.

Revision ID: db015_product_provenance
Revises: db014_product_versioning
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db015_product_provenance"
down_revision: Union[str, None] = "db014_product_versioning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column(
            "source",
            sa.String(length=128),
            server_default=sa.text("'V3 Appendix C'"),
            nullable=False,
        ),
    )
    op.add_column(
        "products",
        sa.Column("is_synthetic", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.create_check_constraint(
        "ck_products_source_nonblank", "products", "length(trim(source)) > 0"
    )
    op.create_check_constraint(
        "ck_products_synthetic_source_label",
        "products",
        "is_synthetic OR source <> 'V3 Appendix C'",
    )


def downgrade() -> None:
    op.drop_constraint("ck_products_synthetic_source_label", "products", type_="check")
    op.drop_constraint("ck_products_source_nonblank", "products", type_="check")
    op.drop_column("products", "is_synthetic")
    op.drop_column("products", "source")
