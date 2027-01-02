"""Store explicit laptop ports and accessory requirements.

Revision ID: db018_explicit_ports
Revises: db017_laptop_spec_values
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db018_explicit_ports"
down_revision: Union[str, None] = "db017_laptop_spec_values"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products", sa.Column("requires_port", sa.String(length=16), nullable=True)
    )
    op.add_column("laptop_specs", sa.Column("ports", sa.JSON(), nullable=True))
    op.create_check_constraint(
        "ck_products_requires_port",
        "products",
        "requires_port IS NULL OR requires_port IN ('USB-A', 'USB-C')",
    )
    op.create_check_constraint(
        "ck_laptop_specs_ports_json_array",
        "laptop_specs",
        "ports IS NULL OR json_typeof(ports) = 'array'",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_laptop_specs_ports_json_array", "laptop_specs", type_="check"
    )
    op.drop_constraint("ck_products_requires_port", "products", type_="check")
    op.drop_column("laptop_specs", "ports")
    op.drop_column("products", "requires_port")
