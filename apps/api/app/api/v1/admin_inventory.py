"""Protected reads for product inventory balances and movement history."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from app.api.v1.auth import require_admin
from app.database import DatabaseConfigurationError, get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.models import Inventory, Product, StockMovement

_ERROR = {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}


def _admin_inventory_session() -> Iterator[Session]:
    """Translate database configuration and availability errors to a safe 503."""
    try:
        yield from get_db()
    except (DatabaseConfigurationError, OperationalError, PoolTimeout):
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE"},
        ) from None


class AdminStockMovementItem(BaseModel):
    """One append-only inventory ledger entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_item_id: UUID | None
    delta: int
    movement_type: str
    reason: str
    operation_key: str
    created_at: datetime


class AdminInventoryDetail(BaseModel):
    """The current balance and its complete, deterministically ordered ledger."""

    product_id: UUID
    sku: str
    stock: int | None
    inventory_version: int | None
    ledger_total: int
    movements: list[AdminStockMovementItem]


router = APIRouter(
    prefix="/admin/inventory",
    tags=["administration"],
    dependencies=[Depends(require_admin)],
    responses={401: _ERROR, 403: _ERROR, 503: _ERROR},
)


@router.get(
    "/{sku}",
    response_model=AdminInventoryDetail,
    summary="Read an inventory balance and its complete stock movement history",
    responses={
        200: {"headers": REQUEST_ID_DOC},
        401: _ERROR,
        403: _ERROR,
        404: _ERROR,
        422: _ERROR,
        503: _ERROR,
    },
)
def read_admin_inventory(
    sku: Annotated[str, Path(max_length=64, pattern=r"^[^\x00]+$")],
    response: Response,
    session: Session = Depends(_admin_inventory_session),
) -> AdminInventoryDetail:
    """Read balance and ledger from one database snapshot for an administrator."""
    rows = session.execute(
        select(
            Product.id,
            Product.sku,
            Inventory.stock,
            Inventory.version,
            StockMovement.id,
            StockMovement.order_item_id,
            StockMovement.delta,
            StockMovement.movement_type,
            StockMovement.reason,
            StockMovement.operation_key,
            StockMovement.created_at,
        )
        .select_from(Product)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .outerjoin(StockMovement, StockMovement.product_id == Product.id)
        .where(Product.sku == sku)
        .order_by(StockMovement.created_at.asc().nulls_last(), StockMovement.id.asc().nulls_last())
    ).all()
    if not rows:
        raise HTTPException(status_code=404) from None

    movements = [
        AdminStockMovementItem(
            id=movement_id,
            order_item_id=order_item_id,
            delta=delta,
            movement_type=movement_type,
            reason=reason,
            operation_key=operation_key,
            created_at=created_at,
        )
        for (
            _product_id,
            _sku,
            _stock,
            _inventory_version,
            movement_id,
            order_item_id,
            delta,
            movement_type,
            reason,
            operation_key,
            created_at,
        ) in rows
        if movement_id is not None
    ]
    first = rows[0]
    response.headers["Cache-Control"] = "no-store"
    return AdminInventoryDetail(
        product_id=first[0],
        sku=first[1],
        stock=first[2],
        inventory_version=first[3],
        ledger_total=sum(movement.delta for movement in movements),
        movements=movements,
    )
