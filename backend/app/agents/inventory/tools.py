"""
tools.py (Inventory Agent)
==========================
WHAT THIS FILE DOES
    Defines the tools the Inventory Agent may call (Blueprint 6.5). Each tool is a
    thin wrapper over a service function or the data port and ALWAYS returns a
    typed ToolResult (ok / data / error_code), never raises to the agent
    (Blueprint 6.7).

PIPELINE POSITION
    InventoryAgent.run_cycle()  ->  tools.py  ->  services  ->  InventoryDataPort (DB)

TOOL ALLOW-LIST
    ALLOWED_TOOLS is the complete list. There is intentionally NO approve / send /
    edit-approved-PO tool (Blueprint section 10). The agent has write access only
    to inventory alerts and purchase orders in status "pending_approval".
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from ...services import purchase_order_service as po_service
from ...services.inventory_service import (
    InventoryDataPort,
    MissingSalesDataError,
    ProductStockData,
    StockAnalysis,
    analyze_product,
)

# The explicit allow-list the agent checks before every call.
ALLOWED_TOOLS = frozenset({
    "get_inventory_snapshot",
    "analyze_stock",        # merges compute_velocity + compute_reorder_point
    "create_alert",
    "create_po_draft",
})


@dataclass(frozen=True)
class ToolResult:
    """Uniform tool output so the agent never has to catch exceptions."""
    ok: bool
    data: Any = None
    error_code: str | None = None


class InventoryTools:
    """Tool implementations bound to one data port (DB or in-memory fake)."""

    def __init__(self, port: InventoryDataPort, today_fn=date.today):
        self._port = port
        self._today = today_fn   # injectable so tests control "today"

    # -- read tools ---------------------------------------------------------
    def get_inventory_snapshot(self) -> ToolResult:
        """Read stock levels + 30-day sales + supplier info for all products."""
        try:
            return ToolResult(True, self._port.get_inventory_snapshot())
        except Exception:                      # DB down etc. -> safe error code
            return ToolResult(False, error_code="SNAPSHOT_UNAVAILABLE")

    def analyze_stock(self, product: ProductStockData) -> ToolResult:
        """Deterministic analysis (velocity, cover, reorder point, severity...)."""
        try:
            return ToolResult(True, analyze_product(product, self._today()))
        except MissingSalesDataError:
            return ToolResult(False, error_code="MISSING_SALES_DATA")

    # -- write tools (alerts and DRAFT POs only) ----------------------------
    def create_alert(self, product: ProductStockData, analysis: StockAnalysis,
                     reason: str) -> ToolResult:
        """Write an inventory alert unless the same one is already open."""
        if analysis.severity is None:
            return ToolResult(False, error_code="NO_SEVERITY")
        sev = analysis.severity.value
        if self._port.has_open_alert(product.product_id, sev):
            return ToolResult(False, error_code="DUPLICATE_ALERT")
        details = {
            "available": analysis.available,
            "velocity": round(analysis.velocity, 2),
            "reorder_point": analysis.reorder_point,
            "low_confidence": analysis.low_confidence,
            "predicted_stockout_date": (analysis.predicted_stockout_date.isoformat()
                                        if analysis.predicted_stockout_date else None),
        }
        alert_id = self._port.create_alert(product.product_id, sev, reason, details)
        return ToolResult(True, alert_id)

    def create_po_draft(self, product: ProductStockData, analysis: StockAnalysis,
                        reason: str) -> ToolResult:
        """Write a PO draft if the service rules allow it. Status is always pending_approval."""
        allowed, why = po_service.check_draft_allowed(product, analysis)
        if not allowed:
            return ToolResult(False, error_code=f"DRAFT_NOT_ALLOWED:{why}")
        if self._port.has_open_draft_po(product.product_id):
            return ToolResult(False, error_code="DUPLICATE_DRAFT")
        draft = po_service.build_draft(product, analysis, reason)
        po_id = self._port.create_po_draft(draft.product_id, draft.supplier_id,
                                           draft.quantity, draft.reason)
        return ToolResult(True, po_id)
