from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

POStatus = Literal["pending_approval", "approved", "ordered", "received", "cancelled"]


class InventoryRow(BaseModel):
    product_id: int
    sku: str
    name: str
    is_active: bool
    quantity_on_hand: int
    quantity_reserved: int
    available: int
    reorder_point: int
    reorder_quantity: int
    is_low: bool
    open_alerts: list[str]
    open_purchase_orders: int
    updated_at: datetime


class StockAdjustment(BaseModel):
    change: int = Field(description="Positive adds stock, negative removes it")
    notes: str | None = Field(default=None, max_length=1000)


class AlertOut(BaseModel):
    id: int
    product_id: int
    product_name: str
    severity: str
    status: str
    reason: str
    details: dict[str, Any]
    created_at: datetime
    resolved_at: datetime | None


class POItemOut(BaseModel):
    product_id: int
    name: str
    quantity: int
    unit_cost: Decimal
    line_total: Decimal


class PurchaseOrderOut(BaseModel):
    id: int
    status: str
    supplier_id: int
    supplier_name: str | None
    total_amount: Decimal
    created_by: str
    notes: str | None
    items: list[POItemOut]
    created_at: datetime
    approved_by: int | None
    approved_at: datetime | None
    updated_at: datetime


class RejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ReviewStatus(BaseModel):
    running: bool
    last_report: dict[str, Any] | None
