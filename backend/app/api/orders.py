from __future__ import annotations

from fastapi import APIRouter, status

from ..schemas.orders import (OrderOut, OrderStatus, OrderStatusUpdate, PlaceOrderRequest,
                              ReturnCreate, ReturnOut, ReturnStatus, ReturnStatusUpdate)
from ..services import order_service as orders
from .deps import AdminUser, CurrentUser, DbSession

router = APIRouter(tags=["orders"])


# -- customer ------------------------------------------------------------------
@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def place_order(db: DbSession, user: CurrentUser, body: PlaceOrderRequest | None = None):
    """Place an order from the current cart. Stock is deducted immediately and
    the cart is emptied. 409 if any item is no longer available."""
    body = body or PlaceOrderRequest()
    order = orders.place_order(db, user, body.shipping_address, body.notes)
    db.commit()
    return orders.order_to_dict(db, order)


@router.get("/orders", response_model=list[OrderOut])
def my_orders(db: DbSession, user: CurrentUser):
    return [orders.order_to_dict(db, o) for o in orders.list_orders(db, user)]


@router.get("/orders/{order_id}", response_model=OrderOut)
def my_order(order_id: int, db: DbSession, user: CurrentUser):
    return orders.order_to_dict(db, orders.get_order(db, order_id, user))


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
def cancel_my_order(order_id: int, db: DbSession, user: CurrentUser):
    """Customers can cancel while the order is pending or confirmed."""
    order = orders.cancel_order(db, user, order_id)
    db.commit()
    return orders.order_to_dict(db, order)


@router.post("/returns", response_model=ReturnOut, status_code=status.HTTP_201_CREATED)
def create_return(body: ReturnCreate, db: DbSession, user: CurrentUser):
    """Request a return for a delivered order."""
    request = orders.create_return(db, user, body.order_id, body.reason)
    db.commit()
    return request


@router.get("/returns", response_model=list[ReturnOut])
def my_returns(db: DbSession, user: CurrentUser):
    return orders.list_returns(db, user)


# -- admin ---------------------------------------------------------------------
@router.get("/admin/orders", response_model=list[OrderOut], tags=["admin"])
def all_orders(db: DbSession, admin: AdminUser, status: OrderStatus | None = None):
    return [orders.order_to_dict(db, o) for o in orders.list_orders(db, status=status)]


@router.patch("/admin/orders/{order_id}/status", response_model=OrderOut, tags=["admin"])
def set_order_status(order_id: int, body: OrderStatusUpdate, db: DbSession, admin: AdminUser):
    """pending -> confirmed -> processing -> shipped -> delivered.
    Cancelling (before shipping) puts the stock back."""
    order = orders.change_order_status(db, orders.get_order(db, order_id), body.status, admin)
    db.commit()
    return orders.order_to_dict(db, order)


@router.get("/admin/returns", response_model=list[ReturnOut], tags=["admin"])
def all_returns(db: DbSession, admin: AdminUser, status: ReturnStatus | None = None):
    return orders.list_returns(db, status=status)


@router.patch("/admin/returns/{return_id}", response_model=ReturnOut, tags=["admin"])
def set_return_status(return_id: int, body: ReturnStatusUpdate, db: DbSession,
                      admin: AdminUser):
    """requested -> approved -> completed (stock goes back, order becomes returned),
    or -> rejected."""
    request = orders.change_return_status(db, return_id, body.status, admin)
    db.commit()
    return request
