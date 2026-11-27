"""
Inventory tables.

Additions to the Blueprint schema (needed by services/inventory_service.py):
  * inventory.quantity_reserved   stock held by unshipped orders
  * stock_alerts                  alerts written by the Inventory Agent
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, created_at_column, updated_at_column

if TYPE_CHECKING:
    from .catalog import Product

TRANSACTION_REASONS = ("sale", "restock", "adjustment", "return")
ALERT_SEVERITIES = ("critical", "high", "low")


class Inventory(Base):
    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("quantity_on_hand >= 0", name="on_hand_non_negative"),
        CheckConstraint("quantity_reserved >= 0", name="reserved_non_negative"),
        CheckConstraint("reorder_point >= 0", name="reorder_point_non_negative"),
        CheckConstraint("reorder_quantity > 0", name="reorder_quantity_positive"),
    )

    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    quantity_on_hand: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    quantity_reserved: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reorder_point: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    reorder_quantity: Mapped[int] = mapped_column(Integer, default=50, server_default="50")
    updated_at: Mapped[datetime] = updated_at_column()

    product: Mapped["Product"] = relationship(back_populates="inventory")


class InventoryTransaction(Base):
    """Audit log of every stock change. reason='sale' rows feed sales velocity."""
    __tablename__ = "inventory_transactions"
    __table_args__ = (
        CheckConstraint("reason IN ('sale', 'restock', 'adjustment', 'return')", name="reason"),
        Index("ix_inventory_transactions_product_reason_created",
              "product_id", "reason", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    change_amount: Mapped[int] = mapped_column(Integer)   # +inbound / -outbound
    reason: Mapped[str] = mapped_column(String(50))
    reference_type: Mapped[str | None] = mapped_column(String(30))  # 'order', 'purchase_order'
    reference_id: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class StockAlert(Base):
    __tablename__ = "stock_alerts"
    __table_args__ = (
        CheckConstraint("severity IN ('critical', 'high', 'low')", name="severity"),
        CheckConstraint("status IN ('open', 'resolved')", name="status"),
        # At most one open alert per product + severity (agent idempotency).
        Index("uq_stock_alerts_open", "product_id", "severity", unique=True,
              postgresql_where=text("status = 'open'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    severity: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    reason: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict,
                                                    server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = created_at_column()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
