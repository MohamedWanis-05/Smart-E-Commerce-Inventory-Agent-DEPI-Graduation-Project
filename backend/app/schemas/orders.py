from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatus = Literal["pending", "confirmed", "processing", "shipped", "delivered",
                      "cancelled", "returned"]
ReturnStatus = Literal["requested", "approved", "rejected", "completed"]


# -- cart ----------------------------------------------------------------------
class CartItemAdd(BaseModel):
    product_id: int
    quantity: int = Field(default=1, ge=1, le=100)


class CartItemUpdate(BaseModel):
    quantity: int = Field(ge=1, le=100)


class CartItemOut(BaseModel):
    id: int
    product_id: int
    name: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal
    stock_available: int
    image_url: str | None


class CartOut(BaseModel):
    id: int
    items: list[CartItemOut]
    item_count: int
    subtotal: Decimal


# -- orders --------------------------------------------------------------------
class PlaceOrderRequest(BaseModel):
    """Empty body is fine: the order is built from the current cart."""
    shipping_address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)


class OrderItemOut(BaseModel):
    product_id: int
    name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class OrderOut(BaseModel):
    id: int
    user_id: int
    status: str
    total_amount: Decimal
    shipping_address: str | None
    notes: str | None
    items: list[OrderItemOut]
    created_at: datetime
    updated_at: datetime


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


# -- returns -------------------------------------------------------------------
class ReturnCreate(BaseModel):
    order_id: int
    reason: str | None = Field(default=None, max_length=2000)


class ReturnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    user_id: int
    reason: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class ReturnStatusUpdate(BaseModel):
    status: Literal["approved", "rejected", "completed"]
