from __future__ import annotations

from fastapi import APIRouter

from ..schemas.orders import CartItemAdd, CartItemUpdate, CartOut
from ..services import order_service as orders
from .deps import CurrentUser, DbSession

router = APIRouter(prefix="/cart", tags=["cart"])


@router.get("", response_model=CartOut)
def get_cart(db: DbSession, user: CurrentUser):
    cart = orders.get_cart(db, user)
    db.commit()   # the cart row is created on first visit
    return orders.cart_to_dict(cart)


@router.post("/items", response_model=CartOut)
def add_item(body: CartItemAdd, db: DbSession, user: CurrentUser):
    """Adding a product that is already in the cart increases its quantity."""
    cart = orders.add_to_cart(db, user, body.product_id, body.quantity)
    db.commit()
    return orders.cart_to_dict(cart)


@router.patch("/items/{item_id}", response_model=CartOut)
def update_item(item_id: int, body: CartItemUpdate, db: DbSession, user: CurrentUser):
    cart = orders.update_cart_item(db, user, item_id, body.quantity)
    db.commit()
    return orders.cart_to_dict(cart)


@router.delete("/items/{item_id}", response_model=CartOut)
def remove_item(item_id: int, db: DbSession, user: CurrentUser):
    cart = orders.remove_cart_item(db, user, item_id)
    db.commit()
    return orders.cart_to_dict(cart)
