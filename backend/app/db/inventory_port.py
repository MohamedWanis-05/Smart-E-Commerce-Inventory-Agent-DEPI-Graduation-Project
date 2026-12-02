"""
inventory_port.py
=================
WHAT THIS FILE DOES
    PostgreSQL implementation of services.inventory_service.InventoryDataPort,
    so the Inventory Agent can run against the real database:

        port = PostgresInventoryPort()
        create_inventory_agent(port).run_cycle()

WHERE THE NUMBERS COME FROM
    quantity_on_hand / reserved   inventory
    daily_sales                   inventory_transactions with reason='sale',
                                  grouped by day for the last 30 days
    supplier / lead time / pack   supplier_products where is_preferred
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Callable

from sqlalchemy import Date, cast, exists, func, select
from sqlalchemy.orm import Session, sessionmaker

from ..models import (Inventory, InventoryTransaction, Product, PurchaseOrder,
                      PurchaseOrderItem, StockAlert, SupplierProduct)
from ..models.purchasing import OPEN_PO_STATUSES
from ..services.purchase_order_service import PO_PENDING_STATUS
from ..services.inventory_service import VELOCITY_WINDOW_DAYS, ProductStockData
from .session import get_session_factory, session_scope


class PostgresInventoryPort:
    def __init__(self, session_factory: sessionmaker[Session] | None = None,
                 today_fn: Callable[[], date] = date.today):
        self._factory = session_factory or get_session_factory()
        self._today = today_fn

    # -- reads ----------------------------------------------------------------
    def get_inventory_snapshot(self) -> list[ProductStockData]:
        today = self._today()
        window_start = today - timedelta(days=VELOCITY_WINDOW_DAYS - 1)
        with session_scope(self._factory) as db:
            rows = db.execute(
                select(Product.id, Product.sku, Product.name, Inventory.quantity_on_hand,
                       Inventory.quantity_reserved, SupplierProduct.supplier_id,
                       SupplierProduct.lead_time_days, SupplierProduct.pack_size)
                .join(Inventory, Inventory.product_id == Product.id)
                .outerjoin(SupplierProduct, (SupplierProduct.product_id == Product.id)
                           & SupplierProduct.is_preferred)
                .where(Product.is_active)
                .order_by(Product.id)
            ).all()

            sale_day = cast(InventoryTransaction.created_at, Date)
            first_sale = dict(db.execute(
                select(InventoryTransaction.product_id, func.min(sale_day))
                .where(InventoryTransaction.reason == "sale")
                .group_by(InventoryTransaction.product_id)
            ).all())
            sold: dict[tuple[int, date], int] = {
                (pid, day): int(units) for pid, day, units in db.execute(
                    select(InventoryTransaction.product_id, sale_day,
                           func.sum(-InventoryTransaction.change_amount))
                    .where(InventoryTransaction.reason == "sale", sale_day >= window_start,
                           sale_day <= today)
                    .group_by(InventoryTransaction.product_id, sale_day)
                ).all()
            }

        snapshot = []
        for pid, sku, name, on_hand, reserved, supplier_id, lead, pack in rows:
            daily: list[int] = []
            if pid in first_sale:   # [] = no sales data at all (agent skips it)
                start = max(first_sale[pid], window_start)
                daily = [sold.get((pid, start + timedelta(days=i)), 0)
                         for i in range((today - start).days + 1)]
            snapshot.append(ProductStockData(
                product_id=pid, sku=sku, name=name, quantity_on_hand=on_hand,
                quantity_reserved=reserved, daily_sales=daily, supplier_id=supplier_id,
                lead_time_days=lead, pack_size=pack or 1))
        return snapshot

    def has_open_alert(self, product_id: int, severity: str) -> bool:
        with session_scope(self._factory) as db:
            return bool(db.scalar(select(exists().where(
                StockAlert.product_id == product_id, StockAlert.severity == severity,
                StockAlert.status == "open"))))

    def has_open_draft_po(self, product_id: int) -> bool:
        with session_scope(self._factory) as db:
            return bool(db.scalar(select(exists().where(
                PurchaseOrderItem.product_id == product_id,
                PurchaseOrderItem.purchase_order_id == PurchaseOrder.id,
                PurchaseOrder.status.in_(OPEN_PO_STATUSES)))))

    # -- writes ---------------------------------------------------------------
    def create_alert(self, product_id: int, severity: str, reason: str,
                     details: dict) -> int:
        with session_scope(self._factory) as db:
            alert = StockAlert(product_id=product_id, severity=severity,
                               reason=reason, details=details)
            db.add(alert)
            db.flush()
            return alert.id

    def create_po_draft(self, product_id: int, supplier_id: int, quantity: int,
                        reason: str) -> int:
        with session_scope(self._factory) as db:
            unit_cost = db.scalar(select(SupplierProduct.unit_cost).where(
                SupplierProduct.product_id == product_id,
                SupplierProduct.supplier_id == supplier_id))
            if unit_cost is None:
                raise ValueError(f"supplier {supplier_id} does not supply product {product_id}")
            po = PurchaseOrder(supplier_id=supplier_id, status=PO_PENDING_STATUS, created_by="agent",
                               notes=reason, total_amount=Decimal(unit_cost) * quantity)
            po.items.append(PurchaseOrderItem(product_id=product_id, quantity=quantity,
                                              unit_cost=unit_cost))
            db.add(po)
            db.flush()
            return po.id
