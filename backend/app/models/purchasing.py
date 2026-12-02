"""
Suppliers and purchase orders.

Addition to the Blueprint schema: supplier_products, which links a product to
the supplier that restocks it with lead time, pack size and unit cost. The
Inventory Agent needs these to compute reorder points and draft POs.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric,
                        String, Text, UniqueConstraint, false, text, true)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, created_at_column, updated_at_column

# Lifecycle: pending_approval -> approved -> ordered -> received
#            pending_approval -> cancelled (admin rejected it)
PO_STATUSES = ("pending_approval", "approved", "ordered", "received", "cancelled")
OPEN_PO_STATUSES = ("pending_approval",)


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = created_at_column()


class SupplierProduct(Base):
    __tablename__ = "supplier_products"
    __table_args__ = (
        UniqueConstraint("supplier_id", "product_id"),
        CheckConstraint("lead_time_days > 0", name="lead_time_positive"),
        CheckConstraint("pack_size > 0", name="pack_size_positive"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_non_negative"),
        # Only one preferred supplier per product.
        Index("uq_supplier_products_preferred", "product_id", unique=True,
              postgresql_where=text("is_preferred")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"),
                                            index=True)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7, server_default="7")
    pack_size: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    is_preferred: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("status IN ('pending_approval', 'approved', 'ordered', "
                        "'received', 'cancelled')", name="status"),
        CheckConstraint("created_by IN ('agent', 'admin')", name="created_by"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    status: Mapped[str] = mapped_column(String(30), default="pending_approval",
                                        server_default="pending_approval", index=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    created_by: Mapped[str] = mapped_column(String(20), default="agent", server_default="agent")
    notes: Mapped[str | None] = mapped_column(Text)   # the agent's grounded reason
    created_at: Mapped[datetime] = created_at_column()
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = updated_at_column()

    items: Mapped[list["PurchaseOrderItem"]] = relationship(back_populates="purchase_order",
                                                            cascade="all, delete-orphan")


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="items")
