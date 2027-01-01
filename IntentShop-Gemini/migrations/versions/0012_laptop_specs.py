"""Create a one-to-one laptop specifications table.

Revision ID: db016_laptop_specs
Revises: db015_product_provenance
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db016_laptop_specs"
down_revision: Union[str, None] = "db015_product_provenance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "laptop_specs",
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name="fk_laptop_specs_product_id_products",
        ),
        sa.PrimaryKeyConstraint("product_id", name="pk_laptop_specs"),
    )


def downgrade() -> None:
    op.drop_table("laptop_specs")
