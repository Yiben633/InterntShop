"""Shared SQLAlchemy metadata for accounts, catalog and stock."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Select,
    String,
    UniqueConstraint,
    Uuid,
    func,
    select,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Metadata shared by API models and Alembic schema checks."""


class User(Base):
    """An account identity with a database-enforced case-insensitive email key."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('buyer', 'admin')", name="ck_users_role_allowed"),
        Index("uq_users_email_normalized", "email_normalized", unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    email_normalized: Mapped[str] = mapped_column(
        String(320), Computed("lower(email)", persisted=True), nullable=False
    )
    # Existing seeded identities predate password-based registration and remain usable by ID.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, default="buyer", server_default=text("'buyer'")
    )


class Category(Base):
    """A product classification with one stable, unique code."""

    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("code", name="uq_categories_code"),)

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)


class Product(Base):
    """A catalog item with an unpublished zero-price draft state."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("sku", name="uq_products_sku"),
        CheckConstraint("price_vnd >= 0", name="ck_products_price_vnd_nonnegative"),
        CheckConstraint(
            "NOT active OR price_vnd > 0",
            name="ck_products_active_requires_positive_price",
        ),
        CheckConstraint("version >= 1", name="ck_products_version_positive"),
        CheckConstraint("length(trim(source)) > 0", name="ck_products_source_nonblank"),
        CheckConstraint(
            "is_synthetic OR source <> 'V3 Appendix C'",
            name="ck_products_synthetic_source_label",
        ),
        CheckConstraint(
            "requires_port IS NULL OR requires_port IN ('USB-A', 'USB-C')",
            name="ck_products_requires_port",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    category_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("categories.id", name="fk_products_category_id_categories"),
        nullable=False,
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    price_vnd: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.statement_timestamp(),
    )
    source: Mapped[str] = mapped_column(
        String(128), nullable=False, server_default=text("'V3 Appendix C'")
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    requires_port: Mapped[str | None] = mapped_column(String(16), nullable=True)

    __mapper_args__ = {"version_id_col": version}


class Inventory(Base):
    """A product's nonnegative stock balance with ORM optimistic versioning."""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("stock >= 0", name="ck_inventory_stock_nonnegative"),
        CheckConstraint("version >= 1", name="ck_inventory_version_positive"),
    )

    product_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", name="fk_inventory_product_id_products"),
        primary_key=True,
    )
    stock: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )

    __mapper_args__ = {"version_id_col": version}


class StockMovement(Base):
    """An idempotent, reasoned ledger entry for product stock changes."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        UniqueConstraint("operation_key", name="uq_stock_movements_operation_key"),
        UniqueConstraint(
            "order_item_id", "movement_type", name="uq_stock_movements_order_item_type"
        ),
        Index("ix_stock_movements_actor_user_id", "actor_user_id"),
        CheckConstraint("delta <> 0", name="ck_stock_movements_delta_nonzero"),
        CheckConstraint(
            "length(trim(movement_type)) > 0", name="ck_stock_movements_type_nonblank"
        ),
        CheckConstraint(
            "length(trim(reason)) > 0", name="ck_stock_movements_reason_nonblank"
        ),
        CheckConstraint(
            "length(trim(operation_key)) > 0",
            name="ck_stock_movements_operation_key_nonblank",
        ),
        CheckConstraint(
            r"reason ~ '\S' AND movement_type !~ '^\s|\s$' AND operation_key !~ '^\s|\s$'",
            name="ck_stock_movements_text",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    product_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", name="fk_stock_movements_product_id_products"),
        nullable=False,
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_stock_movements_actor_user_id_users",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    # A nullable order-item key is retained now; its FK is added when M11 creates order_items.
    order_item_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    operation_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LaptopSpec(Base):
    """The optional one-to-one specifications row attached to a product."""

    __tablename__ = "laptop_specs"
    __table_args__ = (
        CheckConstraint(
            "ram_gb IS NULL OR ram_gb > 0", name="ck_laptop_specs_ram_positive"
        ),
        CheckConstraint(
            "ssd_gb IS NULL OR ssd_gb > 0", name="ck_laptop_specs_ssd_positive"
        ),
        CheckConstraint(
            "weight_g IS NULL OR weight_g > 0",
            name="ck_laptop_specs_weight_positive_when_known",
        ),
        CheckConstraint(
            "vram_gb IS NULL OR vram_gb >= 0",
            name="ck_laptop_specs_vram_nonnegative",
        ),
        CheckConstraint(
            "gpu_type IS NULL OR gpu_type IN ('integrated', 'discrete')",
            name="ck_laptop_specs_gpu_type",
        ),
        CheckConstraint(
            "gpu_type IS NULL OR vram_gb IS NULL OR "
            "(gpu_type = 'integrated' AND vram_gb = 0) OR "
            "(gpu_type = 'discrete' AND vram_gb > 0)",
            name="ck_laptop_specs_gpu_vram",
        ),
        CheckConstraint(
            "ports IS NULL OR json_typeof(ports) = 'array'",
            name="ck_laptop_specs_ports_json_array",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            """ports IS NULL OR CAST(ports AS jsonb) IN (
                '[]', '["USB-A"]', '["USB-C"]', '["USB-A","USB-C"]', '["USB-C","USB-A"]'
            )""",
            name="ck_laptop_specs_port_codes",
        ).ddl_if(dialect="postgresql"),
    )

    product_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", name="fk_laptop_specs_product_id_products"),
        primary_key=True,
    )
    ram_gb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ssd_gb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gpu_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    weight_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vram_gb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ports: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class UserSession(Base):
    """A time-limited session record attached to one existing user."""

    __tablename__ = "sessions"
    __table_args__ = (
        Index(
            "ix_sessions_active_user_expiry",
            "user_id",
            "expires_at",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_sessions_user_id_users"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @classmethod
    def active_for(cls, user_id: UUID) -> Select[UserSession]:
        """Evaluate expiry at each lookup, even inside an older transaction."""
        return select(cls).where(
            cls.user_id == user_id,
            cls.revoked_at.is_(None),
            cls.expires_at > func.statement_timestamp(),
        )
