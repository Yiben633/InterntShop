"""Add normalized nullable attributes to laptop specifications.

Revision ID: db017_laptop_spec_values
Revises: db016_laptop_specs
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "db017_laptop_spec_values"
down_revision: Union[str, None] = "db016_laptop_specs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("laptop_specs", sa.Column("ram_gb", sa.Integer(), nullable=True))
    op.add_column("laptop_specs", sa.Column("ssd_gb", sa.Integer(), nullable=True))
    op.add_column("laptop_specs", sa.Column("gpu_type", sa.String(length=16), nullable=True))
    op.add_column("laptop_specs", sa.Column("weight_g", sa.Integer(), nullable=True))
    op.add_column("laptop_specs", sa.Column("vram_gb", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_laptop_specs_ram_positive", "laptop_specs", "ram_gb IS NULL OR ram_gb > 0"
    )
    op.create_check_constraint(
        "ck_laptop_specs_ssd_positive", "laptop_specs", "ssd_gb IS NULL OR ssd_gb > 0"
    )
    op.create_check_constraint(
        "ck_laptop_specs_weight_positive_when_known",
        "laptop_specs",
        "weight_g IS NULL OR weight_g > 0",
    )
    op.create_check_constraint(
        "ck_laptop_specs_vram_nonnegative",
        "laptop_specs",
        "vram_gb IS NULL OR vram_gb >= 0",
    )
    op.create_check_constraint(
        "ck_laptop_specs_gpu_type",
        "laptop_specs",
        "gpu_type IS NULL OR gpu_type IN ('integrated', 'discrete')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_laptop_specs_gpu_type", "laptop_specs", type_="check")
    op.drop_constraint(
        "ck_laptop_specs_vram_nonnegative", "laptop_specs", type_="check"
    )
    op.drop_constraint(
        "ck_laptop_specs_weight_positive_when_known", "laptop_specs", type_="check"
    )
    op.drop_constraint("ck_laptop_specs_ssd_positive", "laptop_specs", type_="check")
    op.drop_constraint("ck_laptop_specs_ram_positive", "laptop_specs", type_="check")
    op.drop_column("laptop_specs", "vram_gb")
    op.drop_column("laptop_specs", "weight_g")
    op.drop_column("laptop_specs", "gpu_type")
    op.drop_column("laptop_specs", "ssd_gb")
    op.drop_column("laptop_specs", "ram_gb")
