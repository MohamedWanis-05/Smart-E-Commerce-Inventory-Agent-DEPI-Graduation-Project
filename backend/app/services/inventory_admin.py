"""
inventory_admin.py
==================
Admin-side inventory: stock overview, manual adjustments, alerts, and the
purchase-order approval flow (FR-6, human in the loop).

PURCHASE ORDER FLOW
    pending_approval --approve--> approved --mark ordered--> ordered --receive--> received
    pending_approval / approved --reject--> cancelled

    Only an admin moves a PO out of pending_approval. Receiving adds the
    quantities to stock (reason='restock') and resolves the products' open
    alerts.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..models import (Inventory, InventoryTransaction, Product, PurchaseOrder,
                      PurchaseOrderItem, StockAlert, Supplier, User)
from .errors import Conflict, NotFound


def _now() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# Stock
# =============================================================================
def list_inventory(db: Session) -> list[dict]:
    open_alerts: dict[int, list[str]] = {}
    for product_id, severity in db.execute(
            select(StockAlert.product_id, StockAlert.severity)
            .where(StockAlert.status == "open")):
        open_alerts.setdefault(product_id, []).append(severity)
    pending_pos = dict(db.execute(
        select(PurchaseOrderItem.product_id, func.count(PurchaseOrder.id))
        .join(PurchaseOrder)
        .where(PurchaseOrder.status.in_(("pending_approval", "approved", "ordered")))
        .group_by(PurchaseOrderItem.product_id)).all())

    rows = db.execute(select(Product, Inventory).join(Inventory).order_by(Product.id)).all()
    result = []
    for product, inv in rows:
        available = inv.quantity_on_hand - inv.quantity_reserved
        result.append({
            "product_id": product.id, "sku": product.sku, "name": product.name,
            "is_active": product.is_active, "quantity_on_hand": inv.quantity_on_hand,
            "quantity_reserved": inv.quantity_reserved, "available": available,
            "reorder_point": inv.reorder_point, "reorder_quantity": inv.reorder_quantity,
            "is_low": available <= inv.reorder_point,
            "open_alerts": sorted(open_alerts.get(product.id, [])),
            "open_purchase_orders": pending_pos.get(product.id, 0),
            "updated_at": inv.updated_at,
        })
    return result


def adjust_stock(db: Session, product_id: int, change: int, notes: str | None,
                 admin: User) -> None:
    inv = db.scalar(select(Inventory).where(Inventory.product_id == product_id)
                    .with_for_update().execution_options(populate_existing=True))
    if inv is None:
        raise NotFound(f"Product {product_id} has no inventory record")
    if inv.quantity_on_hand + change < 0:
        raise Conflict(f"Only {inv.quantity_on_hand} unit(s) on hand; cannot remove {-change}")
    inv.quantity_on_hand += change
    db.add(InventoryTransaction(product_id=product_id, change_amount=change,
                                reason="adjustment", notes=notes, created_by=admin.id))
    db.flush()


# =============================================================================
# Alerts
# =============================================================================
def list_alerts(db: Session, status: str | None = "open") -> list[dict]:
    stmt = (select(StockAlert, Product.name).join(Product, Product.id == StockAlert.product_id)
            .order_by(StockAlert.id.desc()))
    if status:
        stmt = stmt.where(StockAlert.status == status)
    return [{"id": a.id, "product_id": a.product_id, "product_name": name,
             "severity": a.severity, "status": a.status, "reason": a.reason,
             "details": a.details, "created_at": a.created_at, "resolved_at": a.resolved_at}
            for a, name in db.execute(stmt)]


def resolve_alert(db: Session, alert_id: int) -> None:
    alert = db.get(StockAlert, alert_id)
    if alert is None:
        raise NotFound(f"Alert {alert_id} not found")
    if alert.status != "open":
        raise Conflict("Alert is already resolved")
    alert.status, alert.resolved_at = "resolved", _now()
    db.flush()


# =============================================================================
# Purchase orders
# =============================================================================
def po_to_dict(db: Session, po: PurchaseOrder) -> dict:
    names = dict(db.execute(select(Product.id, Product.name).where(
        Product.id.in_([i.product_id for i in po.items]))).all())
    supplier = db.get(Supplier, po.supplier_id)
    return {
        "id": po.id, "status": po.status, "supplier_id": po.supplier_id,
        "supplier_name": supplier.name if supplier else None,
        "total_amount": po.total_amount, "created_by": po.created_by, "notes": po.notes,
        "created_at": po.created_at, "approved_by": po.approved_by,
        "approved_at": po.approved_at, "updated_at": po.updated_at,
        "items": [{"product_id": i.product_id, "name": names.get(i.product_id, ""),
                   "quantity": i.quantity, "unit_cost": i.unit_cost,
                   "line_total": i.unit_cost * i.quantity} for i in po.items],
    }


def list_purchase_orders(db: Session, status: str | None = None) -> list[PurchaseOrder]:
    stmt = select(PurchaseOrder).options(selectinload(PurchaseOrder.items)) \
        .order_by(PurchaseOrder.id.desc())
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    return list(db.scalars(stmt))


def get_purchase_order(db: Session, po_id: int, *, lock: bool = False) -> PurchaseOrder:
    stmt = select(PurchaseOrder).where(PurchaseOrder.id == po_id) \
        .options(selectinload(PurchaseOrder.items))
    if lock:   # serialise two admins clicking at the same time
        stmt = stmt.with_for_update(of=PurchaseOrder).execution_options(populate_existing=True)
    po = db.scalar(stmt)
    if po is None:
        raise NotFound(f"Purchase order {po_id} not found")
    return po


def _move(db: Session, po_id: int, allowed_from: tuple[str, ...], action: str) -> PurchaseOrder:
    po = get_purchase_order(db, po_id, lock=True)
    if po.status not in allowed_from:
        raise Conflict(f"Cannot {action} a purchase order that is {po.status}")
    return po


def approve_purchase_order(db: Session, po_id: int, admin: User) -> PurchaseOrder:
    po = _move(db, po_id, ("pending_approval",), "approve")
    po.status, po.approved_by, po.approved_at = "approved", admin.id, _now()
    db.flush()
    return po


def reject_purchase_order(db: Session, po_id: int, admin: User,
                          reason: str | None) -> PurchaseOrder:
    po = _move(db, po_id, ("pending_approval", "approved"), "reject")
    po.status = "cancelled"
    note = f"Rejected by {admin.email}" + (f": {reason}" if reason else "")
    po.notes = f"{po.notes}\n{note}" if po.notes else note
    db.flush()
    return po


def mark_purchase_order_ordered(db: Session, po_id: int) -> PurchaseOrder:
    po = _move(db, po_id, ("approved",), "mark as ordered")
    po.status = "ordered"
    db.flush()
    return po


def receive_purchase_order(db: Session, po_id: int, admin: User) -> PurchaseOrder:
    po = _move(db, po_id, ("approved", "ordered"), "receive")
    product_ids = sorted(i.product_id for i in po.items)
    stock = {inv.product_id: inv for inv in db.scalars(
        select(Inventory).where(Inventory.product_id.in_(product_ids))
        .order_by(Inventory.product_id).with_for_update()
        .execution_options(populate_existing=True))}
    for item in po.items:
        stock[item.product_id].quantity_on_hand += item.quantity
        db.add(InventoryTransaction(product_id=item.product_id, change_amount=item.quantity,
                                    reason="restock", reference_type="purchase_order",
                                    reference_id=po.id, created_by=admin.id))
    for alert in db.scalars(select(StockAlert).where(StockAlert.product_id.in_(product_ids),
                                                     StockAlert.status == "open")):
        alert.status, alert.resolved_at = "resolved", _now()
    po.status = "received"
    db.flush()
    return po
