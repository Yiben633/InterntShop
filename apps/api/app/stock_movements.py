"""Atomic stock ledger writes with operation-key idempotency."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Inventory, StockMovement


class StockMovementKeyReuseError(ValueError):
    """An operation key was reused with a different movement payload."""


def record_stock_movement(
    session: Session,
    *,
    product_id: UUID,
    delta: int,
    movement_type: str,
    reason: str,
    operation_key: str,
    order_item_id: UUID | None = None,
) -> tuple[StockMovement, bool]:
    """Write one movement and update its balance in the caller's transaction.

    Replaying the exact payload returns its existing ledger row and does not touch
    inventory. Reusing a key with different data fails closed.
    """
    insert_statement = (
        insert(StockMovement)
        .values(
            product_id=product_id,
            order_item_id=order_item_id,
            delta=delta,
            movement_type=movement_type,
            reason=reason,
            operation_key=operation_key,
        )
        .on_conflict_do_nothing(constraint="uq_stock_movements_operation_key")
        .returning(StockMovement.id)
    )
    movement_id = session.scalar(insert_statement)
    if movement_id is None:
        existing = session.scalar(
            select(StockMovement).where(StockMovement.operation_key == operation_key)
        )
        if existing is None:
            raise RuntimeError("The conflicting stock movement was not available to read.")
        same_payload = (
            existing.product_id == product_id
            and existing.order_item_id == order_item_id
            and existing.delta == delta
            and existing.movement_type == movement_type
            and existing.reason == reason
        )
        if not same_payload:
            raise StockMovementKeyReuseError(
                "The operation key already belongs to a different stock movement."
            )
        return existing, False

    updated_product_id = session.scalar(
        update(Inventory)
        .where(Inventory.product_id == product_id)
        .values(stock=Inventory.stock + delta, version=Inventory.version + 1)
        .returning(Inventory.product_id)
    )
    if updated_product_id is None:
        raise LookupError("The product does not have an inventory balance.")

    movement = session.get(StockMovement, movement_id)
    if movement is None:
        raise RuntimeError("The inserted stock movement could not be loaded.")
    return movement, True
