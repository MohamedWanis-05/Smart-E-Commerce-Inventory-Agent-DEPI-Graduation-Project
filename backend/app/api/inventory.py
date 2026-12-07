"""
Admin inventory and purchase-order endpoints (Blueprint 7.6, FR-6).
Every route here requires an admin token.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Response, status

from ..agents.inventory import service as inventory_agent
from ..schemas.inventory import (AlertOut, InventoryRow, POStatus, PurchaseOrderOut,
                                 RejectRequest, ReviewStatus, StockAdjustment)
from ..services import inventory_admin as admin_svc
from .deps import AdminUser, DbSession

log = logging.getLogger("api.inventory")
router = APIRouter(tags=["admin"])

_review_task: asyncio.Task | None = None


# -- stock and alerts ----------------------------------------------------------
@router.get("/inventory", response_model=list[InventoryRow])
def stock_levels(db: DbSession, admin: AdminUser):
    """Stock per product, with its open alerts and open purchase orders."""
    return admin_svc.list_inventory(db)


@router.post("/inventory/{product_id}/adjust", response_model=list[InventoryRow])
def adjust_stock(product_id: int, body: StockAdjustment, db: DbSession, admin: AdminUser):
    """Manual correction (stock count, damage...). Logged as reason='adjustment'."""
    admin_svc.adjust_stock(db, product_id, body.change, body.notes, admin)
    db.commit()
    return admin_svc.list_inventory(db)


@router.get("/inventory/alerts", response_model=list[AlertOut])
def alerts(db: DbSession, admin: AdminUser, status: str | None = "open"):
    """status=open (default), resolved, or empty for all."""
    return admin_svc.list_alerts(db, status or None)


@router.post("/inventory/alerts/{alert_id}/resolve", status_code=status.HTTP_204_NO_CONTENT)
def resolve_alert(alert_id: int, db: DbSession, admin: AdminUser):
    admin_svc.resolve_alert(db, alert_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -- Inventory Agent -----------------------------------------------------------
def _review_running() -> bool:
    return _review_task is not None and not _review_task.done()


def _log_task_result(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("inventory review failed", exc_info=task.exception())


@router.get("/inventory/review", response_model=ReviewStatus)
async def review_status(admin: AdminUser):
    """Whether a review is running, and the report of the last finished one."""
    return ReviewStatus(running=_review_running(), last_report=inventory_agent.get_last_run())


@router.post("/inventory/review", response_model=ReviewStatus)
async def run_review(admin: AdminUser, response: Response, wait: bool = False):
    """Run the Inventory Agent now (the admin "refresh" button).

    By default it starts in the background and returns 202; poll
    GET /inventory/review for the report. wait=true returns when it is done.
    """
    global _review_task
    if _review_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "An inventory review is already running")
    if wait:
        report = await inventory_agent.run_inventory_review()
        return ReviewStatus(running=False, last_report=report.to_dict())
    _review_task = asyncio.create_task(inventory_agent.run_inventory_review())
    _review_task.add_done_callback(_log_task_result)
    response.status_code = status.HTTP_202_ACCEPTED
    return ReviewStatus(running=True, last_report=inventory_agent.get_last_run())


# -- purchase orders -----------------------------------------------------------
@router.get("/purchase-orders", response_model=list[PurchaseOrderOut])
def purchase_orders(db: DbSession, admin: AdminUser, status: POStatus | None = None):
    """Filter with ?status=pending_approval to see what waits for approval."""
    return [admin_svc.po_to_dict(db, po) for po in admin_svc.list_purchase_orders(db, status)]


@router.get("/purchase-orders/{po_id}", response_model=PurchaseOrderOut)
def purchase_order(po_id: int, db: DbSession, admin: AdminUser):
    return admin_svc.po_to_dict(db, admin_svc.get_purchase_order(db, po_id))


@router.post("/purchase-orders/{po_id}/approve", response_model=PurchaseOrderOut)
def approve(po_id: int, db: DbSession, admin: AdminUser):
    po = admin_svc.approve_purchase_order(db, po_id, admin)
    db.commit()
    return admin_svc.po_to_dict(db, po)


@router.post("/purchase-orders/{po_id}/reject", response_model=PurchaseOrderOut)
def reject(po_id: int, db: DbSession, admin: AdminUser, body: RejectRequest | None = None):
    po = admin_svc.reject_purchase_order(db, po_id, admin, body.reason if body else None)
    db.commit()
    return admin_svc.po_to_dict(db, po)


@router.post("/purchase-orders/{po_id}/mark-ordered", response_model=PurchaseOrderOut)
def mark_ordered(po_id: int, db: DbSession, admin: AdminUser):
    """The approved PO was sent to the supplier."""
    po = admin_svc.mark_purchase_order_ordered(db, po_id)
    db.commit()
    return admin_svc.po_to_dict(db, po)


@router.post("/purchase-orders/{po_id}/receive", response_model=PurchaseOrderOut)
def receive(po_id: int, db: DbSession, admin: AdminUser):
    """The goods arrived: stock goes up and the products' open alerts close."""
    po = admin_svc.receive_purchase_order(db, po_id, admin)
    db.commit()
    return admin_svc.po_to_dict(db, po)
