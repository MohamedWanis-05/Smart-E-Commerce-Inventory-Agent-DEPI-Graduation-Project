"""
inventory_service.py
====================
WHAT THIS FILE DOES
    Holds ALL inventory arithmetic for the Inventory Agent (Blueprint section 5.7).
    It is pure, deterministic Python: no database, no LLM, no network.
    That makes it easy to unit test (NFR-06: "the LLM never does math").

PIPELINE (what happens to one product)
    ProductStockData (raw numbers from the DB)
        -> available_stock()      on_hand - reserved
        -> sales_velocity()       units sold in last 30 days / 30
        -> days_of_cover()        available / velocity
        -> safety_stock()         z * sigma * sqrt(lead)  (or a fallback)
        -> reorder_point()        velocity * lead + safety
        -> classify_severity()    critical / high / low / None
        -> predict_stockout()     today + days_of_cover vs. restock arrival
        -> suggested_reorder_quantity()
        -> StockAnalysis          (one result object the agent consumes)

WHO USES IT
    agents/inventory/tools.py  (wraps these functions as agent tools)
    purchase_order_service.py  (uses the suggested quantity)
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Protocol

# --------------------------------------------------------------------------
# Constants (all from Blueprint section 5.7 unless marked [Assume])
# --------------------------------------------------------------------------
VELOCITY_WINDOW_DAYS = 30        # velocity = units sold in the last 30 days / 30
MIN_HISTORY_DAYS = 14            # sigma needs at least 14 days of history
Z_SCORE_95 = 1.65                # 95 percent service level
FALLBACK_SAFETY_FACTOR = 0.10    # no history: safety = 10% * velocity * lead time
LOW_SEVERITY_BAND = 0.20         # "low" = within 20% above the reorder point
DEFAULT_LEAD_TIME_DAYS = 7       # [Assume] used ONLY for alerting when a product has no supplier
DEFAULT_REVIEW_PERIOD_DAYS = 7   # [Assume] how often we re-order (needs team approval)


class Severity(str, Enum):
    """Alert severity levels (Blueprint 5.7)."""
    CRITICAL = "critical"
    HIGH = "high"
    LOW = "low"


class MissingSalesDataError(Exception):
    """Raised when a product has no sales data at all (UC-05 exception E1).
    The agent catches it, skips the product and logs a data-quality warning."""


# --------------------------------------------------------------------------
# Input / output data shapes
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ProductStockData:
    """Raw facts about one product, as the data layer returns them."""
    product_id: int
    sku: str
    name: str
    quantity_on_hand: int
    quantity_reserved: int
    # Units sold per day, oldest first. [] means "no data at all" (error).
    # [0, 0, ...] means "data exists but nothing sold" (velocity = 0, fine).
    daily_sales: list[int] = field(default_factory=list)
    supplier_id: int | None = None       # None => cannot create a PO draft
    lead_time_days: int | None = None    # from supplier_products
    pack_size: int = 1                   # supplier pack size for rounding
    review_period_days: int = DEFAULT_REVIEW_PERIOD_DAYS


@dataclass(frozen=True)
class StockAnalysis:
    """Everything the agent needs to know about one product after analysis."""
    product_id: int
    available: int
    velocity: float
    days_of_cover: float                 # math.inf when velocity is zero
    safety_stock: float
    reorder_point: int
    lead_time_days: int
    severity: Severity | None            # None => product is healthy
    low_confidence: bool                 # True when history < 14 days
    predicted_stockout_date: date | None
    stockout_before_restock: bool        # predicted to run out before a PO could arrive
    suggested_reorder_qty: int


# --------------------------------------------------------------------------
# Step 1: basic quantities
# --------------------------------------------------------------------------
def available_stock(quantity_on_hand: int, quantity_reserved: int) -> int:
    """Stock we can still sell = on hand minus what carts/orders reserved."""
    return quantity_on_hand - quantity_reserved


def sales_velocity(daily_sales: list[int]) -> float:
    """Units per day = units sold in the last 30 days / 30 (TC-INV-01)."""
    window = daily_sales[-VELOCITY_WINDOW_DAYS:]
    if not window:
        return 0,0
    return sum(window) / len(window)


def days_of_cover(available: int, velocity: float) -> float:
    """How many days the current stock lasts. Infinite if nothing is selling."""
    if velocity <= 0:
        return math.inf
    return available / velocity


# --------------------------------------------------------------------------
# Step 2: safety stock and reorder point
# --------------------------------------------------------------------------
def safety_stock(daily_sales: list[int], velocity: float,
                 lead_time_days: int) -> tuple[float, bool]:
    """Return (safety_stock, low_confidence).

    Enough history  -> z * sigma_daily * sqrt(lead_time)   (statistical)
    Short history   -> 10% * velocity * lead_time, flagged low confidence.
    """
    if len(daily_sales) >= MIN_HISTORY_DAYS:
        sigma_daily = statistics.stdev(daily_sales[-VELOCITY_WINDOW_DAYS:])
        return Z_SCORE_95 * sigma_daily * math.sqrt(lead_time_days), False
    return FALLBACK_SAFETY_FACTOR * velocity * lead_time_days, True


def reorder_point(velocity: float, lead_time_days: int, safety: float) -> float:
    """Reorder point = demand during the lead time + safety stock (TC-INV-02)."""
    return velocity * lead_time_days + safety


# --------------------------------------------------------------------------
# Step 3: severity and stockout prediction
# --------------------------------------------------------------------------
def classify_severity(available: int, velocity: float, cover: float,
                      lead_time_days: int, rop: float) -> Severity | None:
    """Apply the alert rules from Blueprint 5.7, strongest rule first."""
    if available <= 0:
        return Severity.CRITICAL                      # already out of stock
    if velocity > 0 and cover < lead_time_days:
        return Severity.CRITICAL                      # will run out before restock
    if available <= rop:
        return Severity.HIGH                          # at or below reorder point
    if available <= rop * (1 + LOW_SEVERITY_BAND):
        return Severity.LOW                           # approaching reorder point
    return None                                       # healthy


def predict_stockout(cover: float, lead_time_days: int,
                     today: date) -> tuple[date | None, bool]:
    """Project the depletion date (Blueprint 9.9).

    Returns (depletion_date, runs_out_before_restock).
    Zero velocity => no prediction (None, False).
    """
    if math.isinf(cover):
        return None, False
    depletion = today + timedelta(days=int(cover))
    return depletion, depletion < today + timedelta(days=lead_time_days)


# --------------------------------------------------------------------------
# Step 4: how much to order
# --------------------------------------------------------------------------
def suggested_reorder_quantity(velocity: float, lead_time_days: int,
                               review_period_days: int, safety: float,
                               available: int, pack_size: int = 1) -> int:
    """max(0, velocity*(lead+review) + safety - available), rounded UP to pack size."""
    raw = velocity * (lead_time_days + review_period_days) + safety - available
    if raw <= 0:
        return 0
    pack = max(1, pack_size)
    return math.ceil(raw / pack - 1e-9) * pack


# --------------------------------------------------------------------------
# The one function the agent calls: run every step for one product
# --------------------------------------------------------------------------
def analyze_product(p: ProductStockData, today: date) -> StockAnalysis:
    """Full deterministic analysis of one product."""
    if not p.daily_sales:
        raise MissingSalesDataError(f"no sales data for product {p.product_id}")

    # Without a supplier we still alert, using a default lead time [Assume].
    lead = p.lead_time_days if p.lead_time_days is not None else DEFAULT_LEAD_TIME_DAYS

    avail = available_stock(p.quantity_on_hand, p.quantity_reserved)
    velocity = sales_velocity(p.daily_sales)
    cover = days_of_cover(avail, velocity)
    safety, low_conf = safety_stock(p.daily_sales, velocity, lead)
    rop = reorder_point(velocity, lead, safety)
    severity = classify_severity(avail, velocity, cover, lead, rop)
    depletion, before_restock = predict_stockout(cover, lead, today)
    qty = suggested_reorder_quantity(velocity, lead, p.review_period_days,
                                     safety, avail, p.pack_size)
    return StockAnalysis(
        product_id=p.product_id, available=avail, velocity=velocity,
        days_of_cover=cover, safety_stock=safety,
        reorder_point=math.ceil(rop - 1e-9), lead_time_days=lead,
        severity=severity, low_confidence=low_conf,
        predicted_stockout_date=depletion, stockout_before_restock=before_restock,
        suggested_reorder_qty=qty,
    )


# --------------------------------------------------------------------------
# Data port: what the agent needs from the database layer.
# The Backend dev implements this with SQLAlchemy repositories; tests use an
# in-memory fake. Keeping it a Protocol means services never import the DB.
# --------------------------------------------------------------------------
class InventoryDataPort(Protocol):
    def get_inventory_snapshot(self) -> list[ProductStockData]: ...
    def has_open_alert(self, product_id: int, severity: str) -> bool: ...
    def create_alert(self, product_id: int, severity: str, reason: str,
                     details: dict) -> int: ...
    def has_open_draft_po(self, product_id: int) -> bool: ...
    def create_po_draft(self, product_id: int, supplier_id: int, quantity: int,
                        reason: str) -> int: ...
