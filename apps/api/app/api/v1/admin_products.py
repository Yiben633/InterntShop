"""Read-only administration endpoints for the product catalog."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from app.api.v1.auth import require_admin
from app.database import DatabaseConfigurationError, get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.models import Category, LaptopSpec, Product

_ERROR = {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}


def _admin_products_session() -> Iterator[Session]:
    """Translate configuration and database availability failures to a safe 503."""
    try:
        yield from get_db()
    except (DatabaseConfigurationError, OperationalError, PoolTimeout):
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE"},
        ) from None


class AdminProductSpecifications(BaseModel):
    """Optional known laptop specifications for an administration row."""

    model_config = ConfigDict(from_attributes=True)

    ram_gb: int | None
    ssd_gb: int | None
    gpu_type: str | None
    weight_g: int | None
    vram_gb: int | None
    ports: list[str] | None


class AdminProductItem(BaseModel):
    """Product fields needed to identify and manage a catalog row."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku: str
    name: str
    category_code: str
    price_vnd: int
    active: bool
    version: int
    updated_at: datetime
    source: str
    is_synthetic: bool
    requires_port: Literal["USB-A", "USB-C"] | None
    specifications: AdminProductSpecifications | None


class AdminProductPage(BaseModel):
    """One deterministic page of all products, including unpublished rows."""

    page: int
    page_size: int
    total: int
    items: list[AdminProductItem]


router = APIRouter(
    prefix="/admin/products",
    tags=["administration"],
    dependencies=[Depends(require_admin)],
    responses={401: _ERROR, 403: _ERROR, 503: _ERROR},
)


@router.get(
    "",
    response_model=AdminProductPage,
    summary="List all products for administration",
    responses={
        200: {"headers": REQUEST_ID_DOC},
        401: _ERROR,
        403: _ERROR,
        422: _ERROR,
        503: _ERROR,
    },
)
def list_admin_products(
    response: Response,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    session: Session = Depends(_admin_products_session),
) -> AdminProductPage:
    """Return products in SKU order without filtering out inactive rows."""
    total = session.scalar(select(func.count()).select_from(Product)) or 0
    rows = session.execute(
        select(Product, Category.code, LaptopSpec)
        .join(Category, Category.id == Product.category_id)
        .outerjoin(LaptopSpec, LaptopSpec.product_id == Product.id)
        .order_by(Product.sku.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        AdminProductItem(
            id=product.id,
            sku=product.sku,
            name=product.name,
            category_code=category_code,
            price_vnd=product.price_vnd,
            active=product.active,
            version=product.version,
            updated_at=product.updated_at,
            source=product.source,
            is_synthetic=product.is_synthetic,
            requires_port=cast(
                Literal["USB-A", "USB-C"] | None, product.requires_port
            ),
            specifications=(
                AdminProductSpecifications.model_validate(specifications)
                if specifications is not None
                else None
            ),
        )
        for product, category_code, specifications in rows
    ]
    response.headers["Cache-Control"] = "no-store"
    return AdminProductPage(page=page, page_size=page_size, total=total, items=items)
