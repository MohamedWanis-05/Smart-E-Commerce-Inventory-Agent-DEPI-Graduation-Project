"""
order_service.py
================
Cart, checkout, order lifecycle and return requests.

STOCK RULES
    * Placing an order locks the inventory rows (SELECT ... FOR UPDATE), checks
      that every line is available, deducts quantity_on_hand and writes one
      inventory_transactions row (reason='sale') per line, all in the caller's
      transaction. Two customers buying the last unit cannot both succeed.
    * Cancelling reverses the sale with a positive reason='sale' row, so the
      Inventory Agent's sales velocity does not count cancelled orders.
    * Completing a return puts the items back with reason='return'.

ORDER STATUS FLOW
    pending -> confirmed -> processing -> shipped -> delivered -> returned
    pending / confirmed / processing -> cancelled
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from ..models import (Cart, CartItem, Inventory, InventoryTransaction, Order, OrderItem,
                      Product, ReturnRequest, User)
from .catalog_service import available_stock
from .errors import Conflict, InvalidRequest, NotFound

ORDER_TRANSITIONS = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"processing", "cancelled"},
    "processing": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),      # -> returned only through a completed return request
    "cancelled": set(),
    "returned": set(),
}
CUSTOMER_CANCELLABLE = {"pending", "confirmed"}
RETURN_TRANSITIONS = {
    "requested": {"approved", "rejected"},
    "approved": {"completed", "rejected"},
    "rejected": set(),
    "completed": set(),
}
OPEN_RETURN_STATUSES = ("requested", "approved")
# Matches the store policy (knowledge/policies/returns.md) and the storefront.
RETURN_WINDOW_DAYS = 30


# =============================================================================
# Cart
# =============================================================================
def get_cart(db: Session, user: User) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id).options(
        selectinload(Cart.items).joinedload(CartItem.product).joinedload(Product.inventory)))
    if cart is None:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.flush()
    return cart


def cart_to_dict(cart: Cart) -> dict:
    items, subtotal = [], Decimal("0")
    for item in sorted(cart.items, key=lambda i: i.id):
        product = item.product
        line_total = product.price * item.quantity
        subtotal += line_total
        items.append({
            "id": item.id, "product_id": product.id, "name": product.name,
            "unit_price": product.price, "quantity": item.quantity, "line_total": line_total,
            "stock_available": available_stock(product), "image_url": product.image_url,
        })
    return {"id": cart.id, "items": items, "item_count": sum(i["quantity"] for i in items),
            "subtotal": subtotal}


def _active_product(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None or not product.is_active:
        raise NotFound(f"Product {product_id} not found")
    return product


def _check_available(product: Product, quantity: int) -> None:
    available = available_stock(product)
    if quantity > available:
        raise Conflict(f"Only {available} unit(s) of {product.name} available")


def add_to_cart(db: Session, user: User, product_id: int, quantity: int) -> Cart:
    cart = get_cart(db, user)
    product = _active_product(db, product_id)
    item = next((i for i in cart.items if i.product_id == product_id), None)
    new_quantity = quantity + (item.quantity if item else 0)
    _check_available(product, new_quantity)
    if item:
        item.quantity = new_quantity
    else:
        cart.items.append(CartItem(product_id=product_id, quantity=quantity))
    db.flush()
    db.expire(cart)
    return get_cart(db, user)


def _cart_item(cart: Cart, item_id: int) -> CartItem:
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise NotFound(f"Cart item {item_id} not found")
    return item


def update_cart_item(db: Session, user: User, item_id: int, quantity: int) -> Cart:
    cart = get_cart(db, user)
    item = _cart_item(cart, item_id)
    _check_available(item.product, quantity)
    item.quantity = quantity
    db.flush()
    return cart


def remove_cart_item(db: Session, user: User, item_id: int) -> Cart:
    cart = get_cart(db, user)
    cart.items.remove(_cart_item(cart, item_id))
    db.flush()
    return cart


# =============================================================================
# Orders
# =============================================================================
def _order_query():
    return select(Order).options(selectinload(Order.items))


def order_to_dict(db: Session, order: Order) -> dict:
    names = dict(db.execute(select(Product.id, Product.name).where(
        Product.id.in_([i.product_id for i in order.items]))).all())
    return {
        "id": order.id, "user_id": order.user_id, "status": order.status,
        "total_amount": order.total_amount, "shipping_address": order.shipping_address,
        "notes": order.notes, "created_at": order.created_at, "updated_at": order.updated_at,
        "items": [{"product_id": i.product_id, "name": names.get(i.product_id, ""),
                   "quantity": i.quantity, "unit_price": i.unit_price,
                   "line_total": i.unit_price * i.quantity}
                  for i in sorted(order.items, key=lambda i: i.id)],
    }


def _lock_inventory(db: Session, product_ids: list[int]) -> dict[int, Inventory]:
    """Row locks in a fixed order (by product id) so two checkouts cannot deadlock."""
    rows = db.scalars(select(Inventory).where(Inventory.product_id.in_(product_ids))
                      .order_by(Inventory.product_id).with_for_update()
                      # Re-read the locked rows: the session may hold stale copies.
                      .execution_options(populate_existing=True))
    return {row.product_id: row for row in rows}


def place_order(db: Session, user: User, shipping_address: str | None = None,
                notes: str | None = None) -> Order:
    cart = get_cart(db, user)
    if not cart.items:
        raise InvalidRequest("Your cart is empty")

    items = sorted(cart.items, key=lambda i: i.product_id)
    stock = _lock_inventory(db, [i.product_id for i in items])
    order = Order(user_id=user.id, status="pending", total_amount=Decimal("0"),
                  shipping_address=shipping_address, notes=notes)
    for item in items:
        product = item.product
        inv = stock.get(item.product_id)
        if not product.is_active:
            raise Conflict(f"{product.name} is no longer available")
        available = (inv.quantity_on_hand - inv.quantity_reserved) if inv else 0
        if item.quantity > available:
            raise Conflict(f"Only {max(available, 0)} unit(s) of {product.name} available")
        inv.quantity_on_hand -= item.quantity
        order.items.append(OrderItem(product_id=product.id, quantity=item.quantity,
                                     unit_price=product.price))
        order.total_amount += product.price * item.quantity

    db.add(order)
    db.flush()   # order.id for the transaction references
    for line in order.items:
        db.add(InventoryTransaction(product_id=line.product_id, change_amount=-line.quantity,
                                    reason="sale", reference_type="order",
                                    reference_id=order.id, created_by=user.id))
    cart.items.clear()
    db.flush()
    return order


def list_orders(db: Session, user: User | None = None, status: str | None = None) -> list[Order]:
    """user=None lists every customer's orders (admin)."""
    stmt = _order_query().order_by(Order.id.desc())
    if user is not None:
        stmt = stmt.where(Order.user_id == user.id)
    if status:
        stmt = stmt.where(Order.status == status)
    return list(db.scalars(stmt))


def get_order(db: Session, order_id: int, user: User | None = None) -> Order:
    """With a user, only that user's order is visible (404 otherwise)."""
    order = db.scalar(_order_query().where(Order.id == order_id))
    if order is None or (user is not None and order.user_id != user.id):
        raise NotFound(f"Order {order_id} not found")
    return order


def _restock(db: Session, order: Order, *, reason: str, note: str, actor_id: int) -> None:
    stock = _lock_inventory(db, [i.product_id for i in order.items])
    for line in order.items:
        stock[line.product_id].quantity_on_hand += line.quantity
        db.add(InventoryTransaction(product_id=line.product_id, change_amount=line.quantity,
                                    reason=reason, reference_type="order",
                                    reference_id=order.id, notes=note, created_by=actor_id))


def change_order_status(db: Session, order: Order, new_status: str, actor: User) -> Order:
    allowed = ORDER_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise Conflict(f"Cannot change order from {order.status} to {new_status}")
    if new_status == "cancelled":
        # Reverses the sale rows so cancelled orders do not count as demand.
        _restock(db, order, reason="sale", note=f"Order #{order.id} cancelled",
                 actor_id=actor.id)
    order.status = new_status
    db.flush()
    return order


def cancel_order(db: Session, user: User, order_id: int) -> Order:
    order = get_order(db, order_id, user)
    if order.status not in CUSTOMER_CANCELLABLE:
        raise Conflict(f"An order that is {order.status} can no longer be cancelled")
    return change_order_status(db, order, "cancelled", user)


# =============================================================================
# Returns
# =============================================================================
def create_return(db: Session, user: User, order_id: int, reason: str | None) -> ReturnRequest:
    """Also the entry point for the Support Agent's create_return_request tool."""
    order = get_order(db, order_id, user)
    if order.status != "delivered":
        raise Conflict("Only delivered orders can be returned")
    # A delivered order is not changed again until a return completes, so
    # updated_at is the delivery time.
    if order.updated_at < datetime.now(timezone.utc) - timedelta(days=RETURN_WINDOW_DAYS):
        raise Conflict(f"The {RETURN_WINDOW_DAYS}-day return window for order "
                       f"{order.id} has passed")
    open_request = db.scalar(select(ReturnRequest.id).where(
        ReturnRequest.order_id == order.id, ReturnRequest.status.in_(OPEN_RETURN_STATUSES)))
    if open_request is not None:
        raise Conflict(f"Order {order.id} already has an open return request")
    request = ReturnRequest(order_id=order.id, user_id=user.id, reason=reason)
    db.add(request)
    db.flush()
    return request


def list_returns(db: Session, user: User | None = None,
                 status: str | None = None) -> list[ReturnRequest]:
    stmt = select(ReturnRequest).order_by(ReturnRequest.id.desc())
    if user is not None:
        stmt = stmt.where(ReturnRequest.user_id == user.id)
    if status:
        stmt = stmt.where(ReturnRequest.status == status)
    return list(db.scalars(stmt))


def change_return_status(db: Session, return_id: int, new_status: str,
                         admin: User) -> ReturnRequest:
    request = db.get(ReturnRequest, return_id)
    if request is None:
        raise NotFound(f"Return request {return_id} not found")
    if new_status not in RETURN_TRANSITIONS[request.status]:
        raise Conflict(f"Cannot change return from {request.status} to {new_status}")
    if new_status == "completed":
        order = get_order(db, request.order_id)
        _restock(db, order, reason="return", note=f"Return #{request.id} completed",
                 actor_id=admin.id)
        order.status = "returned"
    request.status = new_status
    request.updated_at = datetime.now(timezone.utc)
    db.flush()
    return request
