"""Protected reads for product inventory balances and movement history."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from app.api.v1.auth import ProfileResponse, require_admin
from app.database import DatabaseConfigurationError, get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.models import Inventory, Product, StockMovement
from app.security import require_same_origin
from app.stock_movements import StockMovementKeyReuseError, record_stock_movement

_ERROR = {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}
_ORIGIN_DOC = {
    "parameters": [
        {
            "in": "header",
            "name": "Origin",
            "required": True,
            "schema": {"type": "string"},
            "description": "The request origin must match the API origin.",
        }
    ]
}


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
    actor_user_id: UUID | None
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


class InventoryAdjustmentRequest(BaseModel):
    """Strict request body for a reasoned inventory adjustment."""

    model_config = ConfigDict(extra="forbid", strict=True)

    delta: int = Field(ge=-2_147_483_648, le=2_147_483_647)
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int = Field(ge=1, le=2_147_483_647)

    @field_validator("delta")
    @classmethod
    def require_nonzero_delta(cls, value: int) -> int:
        if value == 0:
            raise ValueError("An inventory adjustment requires a nonzero delta.")
        return value

    @field_validator("reason")
    @classmethod
    def require_nonblank_reason(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("An inventory adjustment requires a reason.")
        return value.strip()


class InventoryAdjustmentResult(BaseModel):
    """Inventory balance after one ledger-backed adjustment."""

    product_id: UUID
    sku: str
    stock: int
    inventory_version: int
    movement: AdminStockMovementItem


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
            StockMovement.actor_user_id,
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
            actor_user_id=actor_user_id,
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
            actor_user_id,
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


@router.post(
    "/{sku}/adjustments",
    response_model=InventoryAdjustmentResult,
    status_code=201,
    dependencies=[Depends(require_same_origin)],
    openapi_extra=_ORIGIN_DOC,
    responses={
        201: {"headers": REQUEST_ID_DOC},
        401: _ERROR,
        403: _ERROR,
        404: _ERROR,
        409: _ERROR,
        422: _ERROR,
        503: _ERROR,
    },
    summary="Adjust inventory with a required reason and an append-only ledger entry",
)
def adjust_admin_inventory(
    sku: Annotated[str, Path(max_length=64, pattern=r"^[^\x00]+$")],
    payload: InventoryAdjustmentRequest,
    profile: Annotated[ProfileResponse, Depends(require_admin)],
    response: Response,
    operation_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=128,
            pattern=r"^\S(?:.*\S)?$",
        ),
    ],
    session: Session = Depends(_admin_inventory_session),
) -> InventoryAdjustmentResult:
    """Write the movement and stock update in one transaction."""
    try:
        with session.begin():
            product = session.scalar(select(Product).where(Product.sku == sku))
            if product is None:
                raise HTTPException(status_code=404) from None

            # Serialize adjustments for one SKU before checking version or available stock.
            inventory = session.scalar(
                select(Inventory)
                .where(Inventory.product_id == product.id)
                .with_for_update()
            )
            if inventory is None:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "INVENTORY_NOT_INITIALIZED"},
                ) from None

            existing = session.scalar(
                select(StockMovement).where(StockMovement.operation_key == operation_key)
            )
            if existing is not None:
                _require_same_adjustment(
                    existing,
                    product_id=product.id,
                    delta=payload.delta,
                    reason=payload.reason,
                )
                movement = existing
            else:
                if inventory.version != payload.expected_version:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "VERSION_CONFLICT"},
                    ) from None
                adjusted_stock = inventory.stock + payload.delta
                if not 0 <= adjusted_stock <= 2_147_483_647:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "STOCK_CONFLICT"},
                    ) from None

                movement, _created = record_stock_movement(
                    session,
                    product_id=product.id,
                    delta=payload.delta,
                    movement_type="adjustment",
                    reason=payload.reason,
                    operation_key=operation_key,
                    actor_user_id=profile.id,
                )
                _require_same_adjustment(
                    movement,
                    product_id=product.id,
                    delta=payload.delta,
                    reason=payload.reason,
                )
                session.refresh(inventory)

            result = InventoryAdjustmentResult(
                product_id=product.id,
                sku=product.sku,
                stock=inventory.stock,
                inventory_version=inventory.version,
                movement=AdminStockMovementItem.model_validate(movement),
            )
    except StockMovementKeyReuseError:
        raise HTTPException(
            status_code=409,
            detail={"code": "IDEMPOTENCY_CONFLICT"},
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return result


def _require_same_adjustment(
    movement: StockMovement,
    *,
    product_id: UUID,
    delta: int,
    reason: str,
) -> None:
    """Reject an idempotency key that belongs to a different movement."""
    if (
        movement.product_id != product_id
        or movement.delta != delta
        or movement.movement_type != "adjustment"
        or movement.reason != reason
        or movement.order_item_id is not None
    ):
        raise HTTPException(
            status_code=409,
            detail={"code": "IDEMPOTENCY_CONFLICT"},
        ) from None
