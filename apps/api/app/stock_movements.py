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
    actor_user_id: UUID | None = None,
) -> tuple[StockMovement, bool]:
    """Write one movement and update its balance in the caller's transaction.

    Replaying the exact payload returns its existing ledger row and does not touch
    inventory. Reusing a key with different data fails closed.
    """
    if type(delta) is not int or delta == 0:
        raise ValueError("Stock changes require a nonzero integer delta.")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A stock movement requires a reason.")
    for field in (movement_type, operation_key):
        if not isinstance(field, str) or not field or field != field.strip():
            raise ValueError("Movement type and operation key must be nonempty and unpadded.")

    insert_statement = (
        insert(StockMovement)
        .values(
            product_id=product_id,
            actor_user_id=actor_user_id,
            order_item_id=order_item_id,
            delta=delta,
            movement_type=movement_type,
            reason=reason,
            operation_key=operation_key,
        )
        .on_conflict_do_nothing(constraint="uq_stock_movements_operation_key")
        .returning(StockMovement)
    )
    # The caller can catch a missing-balance error and commit other work. Roll
    # back this insert in that case so it cannot consume the operation key.
    with session.begin_nested():
        movement = session.scalar(insert_statement)
        if movement is not None:
            balance = session.scalar(
                update(Inventory)
                .where(Inventory.product_id == product_id)
                .values(stock=Inventory.stock + delta, version=Inventory.version + 1)
                .returning(Inventory)
                .execution_options(populate_existing=True)
            )
            if balance is None:
                raise LookupError("The product does not have an inventory balance.")
            return movement, True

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
