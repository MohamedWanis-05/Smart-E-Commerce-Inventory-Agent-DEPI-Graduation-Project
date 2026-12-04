"""
inventory_tools.py
==================
Single tool layer for the Inventory ReAct agent.

Replaces the old tools.py (deterministic implementations) and the earlier
react_tools.py (LLM adapter) with one module:

    * RunContext    per-run state: snapshot, analysis cache, counters, actions.
    * tools         five JSON-friendly LangChain tools bound to one RunContext.

Invariants
    * The LLM decides WHAT to do: analyze, investigate, alert, or draft.
    * The backend decides the WORDING: alert / PO reasons are generated from
      StockAnalysis. The model never supplies text that reaches the DB.
    * The LLM never supplies a StockAnalysis, a quantity, or an order qty.
    * Write tools recompute the analysis on the backend before writing.
    * No tool raises to the agent: every result is a JSON-safe dict.
    * RunContext is mutable, so one run processes products sequentially.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from langchain_core.tools import tool

from ...services import purchase_order_service as po_service
from ...services.inventory_service import (
    InventoryDataPort,
    MissingSalesDataError,
    ProductStockData,
    StockAnalysis,
    analyze_product,
)

log = logging.getLogger("inventory_agent.tools")


@dataclass(frozen=True)
class ToolResult:
    """Used only by RunContext.load_snapshot()."""

    ok: bool
    data: Any = None
    error_code: str | None = None


# --------------------------------------------------------------------------
# Payloads and wording
# --------------------------------------------------------------------------
def _analysis_payload(analysis: StockAnalysis) -> dict[str, Any]:
    """The numbers the LLM sees from analyze_stock."""
    return {
        "product_id": analysis.product_id,
        "available": analysis.available,
        "velocity": round(analysis.velocity, 2),
        "days_of_cover": (
            None
            if math.isinf(analysis.days_of_cover)
            else round(analysis.days_of_cover, 2)
        ),
        "safety_stock": round(analysis.safety_stock, 2),
        "reorder_point": analysis.reorder_point,
        "lead_time_days": analysis.lead_time_days,
        "severity": analysis.severity.value if analysis.severity else None,
        "low_confidence": analysis.low_confidence,
        "predicted_stockout_date": (
            analysis.predicted_stockout_date.isoformat()
            if analysis.predicted_stockout_date else None
        ),
        "stockout_before_restock": analysis.stockout_before_restock,
        "suggested_reorder_qty": analysis.suggested_reorder_qty,
    }


def _reason(product: ProductStockData, analysis: StockAnalysis) -> str:
    """Backend-generated justification stored with the alert / PO draft.

    Every value here comes from the deterministic analysis, so the text can
    never disagree with the numbers kept in `details`.
    """
    cover = (
        "unlimited"
        if math.isinf(analysis.days_of_cover)
        else f"{analysis.days_of_cover:.1f}"
    )
    severity = analysis.severity.value if analysis.severity else "none"
    return (
        f"{severity} stock for {product.sku}: "
        f"available={analysis.available}, "
        f"velocity={analysis.velocity:.1f}/day, "
        f"cover={cover} day(s), "
        f"reorder_point={analysis.reorder_point}, "
        f"lead_time={analysis.lead_time_days} day(s), "
        f"suggested_qty={analysis.suggested_reorder_qty}."
    )


# --------------------------------------------------------------------------
# Per-run context
# --------------------------------------------------------------------------
@dataclass
class RunContext:
    """Per-run state shared by all tools of one review."""

    port: InventoryDataPort
    today: date
    products: dict[int, ProductStockData] = field(default_factory=dict)
    analyses: dict[int, StockAnalysis] = field(default_factory=dict)
    alerts_created: int = 0
    drafts_created: int = 0
    actions: list[dict[str, Any]] = field(default_factory=list)

    def load_snapshot(self) -> ToolResult:
        try:
            products = self.port.get_inventory_snapshot()
        except Exception:
            log.exception("failed to read inventory snapshot")
            return ToolResult(False, error_code="SNAPSHOT_UNAVAILABLE")
        self.products = {product.product_id: product for product in products}
        return ToolResult(True, data=len(products))

    def get_product(self, product_id: int) -> ProductStockData | None:
        return self.products.get(product_id)

    def get_analysis(self, product_id: int) -> StockAnalysis:
        """Compute once per product; reused by both write tools."""
        if product_id not in self.analyses:
            self.analyses[product_id] = analyze_product(
                self.products[product_id], self.today
            )
        return self.analyses[product_id]

    def add_action(self, tool_name: str, product_id: int, *, ok: bool,
                   error_code: str | None = None,
                   **extra: Any) -> dict[str, Any]:
        """Record a real write attempt (success or failure)."""
        entry: dict[str, Any] = {
            "ok": ok,
            "product_id": product_id,
            "tool": tool_name,
            "error_code": error_code,
            **extra,
        }
        if ok:
            if tool_name == "create_alert":
                self.alerts_created += 1
            elif tool_name == "create_po_draft":
                self.drafts_created += 1
        self.actions.append(entry)
        return entry


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------
def build_inventory_tools(ctx: RunContext) -> list[Any]:
    """Build the tool set bound to one RunContext."""

    @tool
    def analyze_stock(product_id: int) -> dict[str, Any]:
        """Run the deterministic stock analysis for one product.
        Returns severity, velocity, days of cover, reorder point and suggested
        quantity. Use this before deciding on an alert or a purchase order."""
        try:
            if ctx.get_product(product_id) is None:
                return {"ok": False, "error_code": "UNKNOWN_PRODUCT"}
            analysis = ctx.get_analysis(product_id)
            return {"ok": True, "analysis": _analysis_payload(analysis)}
        except MissingSalesDataError:
            return {"ok": False, "error_code": "MISSING_SALES_DATA"}
        except Exception:
            log.exception("analyze_stock failed for product %s", product_id)
            return {"ok": False, "error_code": "ANALYSIS_FAILED"}

    @tool
    def get_sales_trend(product_id: int, window_days: int = 30) -> dict[str, Any]:
        """Analyze recent sales behavior for one product.

        Use this tool when recent demand changes may affect
        the inventory risk assessment or replenishment decision.

        It compares sales in the earlier and later parts of
        the selected window and returns daily averages,
        percentage change, and demand direction (up / down / flat).

        This tool is especially useful when:
        - Recent sales may be increasing or decreasing.
        - The overall average sales rate may hide a recent change.
        - Demand changes may affect stock coverage during
          the supplier lead time.

        Use the result together with analyze_stock.
        This tool provides trend evidence; it does not calculate
        inventory severity or authorize a purchase order."""
        try:
            product = ctx.get_product(product_id)
            if product is None:
                return {"ok": False, "error_code": "UNKNOWN_PRODUCT"}
            if not product.daily_sales:
                return {"ok": False, "error_code": "MISSING_SALES_DATA"}

            window = product.daily_sales[-max(1, window_days):]
            total = sum(window)
            average = total / len(window)

            if len(window) < 2:
                return {
                    "ok": True,
                    "window_days": len(window),
                    "total_units": total,
                    "daily_average": round(average, 2),
                    "change_percent": None,
                    "direction": "flat",
                }

            half = len(window) // 2
            first = sum(window[:half]) / half
            second = sum(window[half:]) / (len(window) - half)

            if first == 0:
                change = None if second == 0 else 100.0
            else:
                change = (second - first) / first * 100

            if change is None:
                direction = "flat" if second == 0 else "up"
            elif change > 5:
                direction = "up"
            elif change < -5:
                direction = "down"
            else:
                direction = "flat"

            return {
                "ok": True,
                "window_days": len(window),
                "total_units": total,
                "daily_average": round(average, 2),
                "first_half_daily_average": round(first, 2),
                "second_half_daily_average": round(second, 2),
                "change_percent": None if change is None else round(change, 2),
                "direction": direction,
            }
        except Exception:
            log.exception("get_sales_trend failed for product %s", product_id)
            return {"ok": False, "error_code": "TOOL_FAILED"}

    @tool
    def check_inventory_data(product_id: int) -> dict[str, Any]:
        """Check one product for missing or inconsistent inventory data such as
        missing sales history, missing supplier, or invalid pack size."""
        try:
            product = ctx.get_product(product_id)
            if product is None:
                return {"ok": False, "error_code": "UNKNOWN_PRODUCT"}

            issues: list[str] = []
            if product.quantity_on_hand < 0:
                issues.append("negative_on_hand")
            if product.quantity_reserved < 0:
                issues.append("negative_reserved")
            if product.quantity_reserved > product.quantity_on_hand:
                issues.append("reserved_exceeds_on_hand")
            if not product.daily_sales:
                issues.append("missing_sales_history")
            if product.supplier_id is None:
                issues.append("missing_supplier")
            if product.lead_time_days is None:
                issues.append("missing_lead_time")
            if product.pack_size <= 0:
                issues.append("invalid_pack_size")
            if not product.sku:
                issues.append("missing_sku")
            if not product.name:
                issues.append("missing_name")

            return {
                "ok": True,
                "product_id": product_id,
                "is_clean": not issues,
                "issues": issues,
            }
        except Exception:
            log.exception("check_inventory_data failed for product %s", product_id)
            return {"ok": False, "error_code": "TOOL_FAILED"}

    @tool
    def create_alert(product_id: int) -> dict[str, Any]:
        """Create an inventory alert for one product. No text is required:
        the backend writes the reason from the analysis."""
        try:
            product = ctx.get_product(product_id)
            if product is None:
                return {"ok": False, "error_code": "UNKNOWN_PRODUCT"}

            analysis = ctx.get_analysis(product_id)
            if analysis.severity is None:
                return {"ok": False, "error_code": "NO_SEVERITY"}

            severity = analysis.severity.value
            if ctx.port.has_open_alert(product_id, severity):
                return {"ok": False, "error_code": "DUPLICATE_ALERT"}

            reason = _reason(product, analysis)
            details = {
                "available": analysis.available,
                "velocity": round(analysis.velocity, 2),
                "reorder_point": analysis.reorder_point,
                "low_confidence": analysis.low_confidence,
                "predicted_stockout_date": (
                    analysis.predicted_stockout_date.isoformat()
                    if analysis.predicted_stockout_date else None
                ),
            }

            try:
                alert_id = ctx.port.create_alert(
                    product_id, severity, reason, details
                )
            except Exception as exc:
                if exc.__class__.__name__ == "IntegrityError":
                    log.warning("duplicate alert raced for product %s", product_id)
                    return {"ok": False, "error_code": "DUPLICATE_ALERT"}
                log.exception("failed to create alert for product %s", product_id)
                return ctx.add_action(
                    "create_alert", product_id,
                    ok=False, error_code="ALERT_WRITE_FAILED",
                )

            return ctx.add_action(
                "create_alert", product_id,
                ok=True, alert_id=alert_id, reason=reason,
            )
        except MissingSalesDataError:
            return {"ok": False, "error_code": "MISSING_SALES_DATA"}
        except Exception:
            log.exception("create_alert failed for product %s", product_id)
            return {"ok": False, "error_code": "TOOL_FAILED"}

    @tool
    def create_po_draft(product_id: int) -> dict[str, Any]:
        """Create a purchase-order draft for one product. The order quantity
        and the reason are computed by the backend; the status is always
        pending_approval."""
        try:
            product = ctx.get_product(product_id)
            if product is None:
                return {"ok": False, "error_code": "UNKNOWN_PRODUCT"}

            analysis = ctx.get_analysis(product_id)
            allowed, why = po_service.check_draft_allowed(product, analysis)
            if not allowed:
                return {"ok": False, "error_code": f"DRAFT_NOT_ALLOWED:{why}"}

            if ctx.port.has_open_draft_po(product_id):
                return {"ok": False, "error_code": "DUPLICATE_DRAFT"}

            reason = _reason(product, analysis)
            draft = po_service.build_draft(product, analysis, reason)
            try:
                po_id = ctx.port.create_po_draft(
                    draft.product_id,
                    draft.supplier_id,
                    draft.quantity,
                    draft.reason,
                )
            except Exception:
                log.exception(
                    "failed to create PO draft for product %s", product_id
                )
                return ctx.add_action(
                    "create_po_draft", product_id,
                    ok=False, error_code="DRAFT_WRITE_FAILED",
                )

            return ctx.add_action(
                "create_po_draft", product_id,
                ok=True, purchase_order_id=po_id, reason=reason,
            )
        except MissingSalesDataError:
            return {"ok": False, "error_code": "MISSING_SALES_DATA"}
        except Exception:
            log.exception("create_po_draft failed for product %s", product_id)
            return {"ok": False, "error_code": "TOOL_FAILED"}

    return [
        analyze_stock,
        get_sales_trend,
        check_inventory_data,
        create_alert,
        create_po_draft,
    ]


# """
# tools.py (Inventory Agent)
# ==========================
# WHAT THIS FILE DOES
#     Defines the tools the Inventory Agent may call (Blueprint 6.5). Each tool is
#     a thin wrapper over a service function or the data port and ALWAYS returns a
#     typed ToolResult (ok / data / error_code), never raises to the agent
#     (Blueprint 6.7).

# PIPELINE POSITION
#     InventoryAgent.run_cycle() -> registry.dispatch_tool() -> tools.py
#     -> services -> InventoryDataPort (DB)

# TOOL ALLOW-LIST
#     ALLOWED_TOOLS is the complete list. There is intentionally NO approve / send /
#     edit-approved-PO tool (Blueprint section 10). The agent has write access only
#     to inventory alerts and purchase orders in status "pending_approval".
# """
# from __future__ import annotations

# import logging
# from dataclasses import dataclass
# from datetime import date
# from typing import Any

# from ...services import purchase_order_service as po_service
# from ...services.inventory_service import (
#     InventoryDataPort,
#     MissingSalesDataError,
#     ProductStockData,
#     StockAnalysis,
#     analyze_product,
# )

# log = logging.getLogger("inventory_agent.tools")

# # The explicit allow-list the agent checks before every call.
# ALLOWED_TOOLS = frozenset({
#     "get_inventory_snapshot",
#     "analyze_stock",        # merges compute_velocity + compute_reorder_point
#     "create_alert",
#     "create_po_draft",
# })


# @dataclass(frozen=True)
# class ToolResult:
#     """Uniform tool output so the agent never has to catch exceptions."""
#     ok: bool
#     data: Any = None
#     error_code: str | None = None


# class InventoryTools:
#     """Tool implementations bound to one data port (DB or in-memory fake)."""

#     def __init__(self, port: InventoryDataPort, today_fn=date.today):
#         self._port = port
#         self._today = today_fn   # injectable so tests control "today"

#     # -- read tools ---------------------------------------------------------
#     def get_inventory_snapshot(self) -> ToolResult:
#         """Read stock levels + 30-day sales + supplier info for all products."""
#         try:
#             return ToolResult(True, self._port.get_inventory_snapshot())
#         except Exception:
#             # DB down, bad query, etc. -> safe error code for the agent.
#             log.exception("failed to read inventory snapshot")
#             return ToolResult(False, error_code="SNAPSHOT_UNAVAILABLE")

#     def analyze_stock(self, product: ProductStockData) -> ToolResult:
#         """Deterministic analysis (velocity, cover, reorder point, severity...)."""
#         try:
#             return ToolResult(True, analyze_product(product, self._today()))
#         except MissingSalesDataError:
#             # UC-05 E1: the agent skips this product and logs a warning.
#             return ToolResult(False, error_code="MISSING_SALES_DATA")
#         except Exception:
#             # Bad numbers, unexpected math error, etc. -> skip this product only.
#             log.exception("failed to analyze product %s", product.product_id)
#             return ToolResult(False, error_code="ANALYSIS_FAILED")

#     # -- write tools (alerts and DRAFT POs only) ----------------------------
#     def create_alert(self, product: ProductStockData, analysis: StockAnalysis,
#                      reason: str) -> ToolResult:
#         """Write an inventory alert unless the same one is already open."""
#         # A healthy product has no severity, so there is nothing to write.
#         if analysis.severity is None:
#             return ToolResult(False, error_code="NO_SEVERITY")

#         sev = analysis.severity.value

#         try:
#             # Fast path: do not even try to insert a duplicate.
#             if self._port.has_open_alert(product.product_id, sev):
#                 return ToolResult(False, error_code="DUPLICATE_ALERT")

#             # Facts stored with the alert so the dashboard can explain it later.
#             details = {
#                 "available": analysis.available,
#                 "velocity": round(analysis.velocity, 2),
#                 "reorder_point": analysis.reorder_point,
#                 "low_confidence": analysis.low_confidence,
#                 "predicted_stockout_date": (
#                     analysis.predicted_stockout_date.isoformat()
#                     if analysis.predicted_stockout_date else None
#                 ),
#             }
#             alert_id = self._port.create_alert(
#                 product.product_id, sev, reason, details
#             )
#             return ToolResult(True, alert_id)

#         except Exception as exc:
#             # The partial unique index can still fire if two cycles race.
#             # We detect it by class name so this file does not import SQLAlchemy.
#             if exc.__class__.__name__ == "IntegrityError":
#                 log.warning(
#                     "duplicate alert raced for product %s", product.product_id
#                 )
#                 return ToolResult(False, error_code="DUPLICATE_ALERT")

#             # Any other write failure is reported, not raised.
#             log.exception(
#                 "failed to create alert for product %s", product.product_id
#             )
#             return ToolResult(False, error_code="ALERT_WRITE_FAILED")

#     def create_po_draft(self, product: ProductStockData, analysis: StockAnalysis,
#                         reason: str) -> ToolResult:
#         """Write a PO draft if the service rules allow it.

#         Status is always pending_approval (the port enforces it).
#         """
#         try:
#             # Pure business rules: severity high/critical, supplier, qty > 0.
#             allowed, why = po_service.check_draft_allowed(product, analysis)
#             if not allowed:
#                 return ToolResult(False, error_code=f"DRAFT_NOT_ALLOWED:{why}")

#             # Do not create a second draft for a product that already has one.
#             if self._port.has_open_draft_po(product.product_id):
#                 return ToolResult(False, error_code="DUPLICATE_DRAFT")

#             # Build the request (quantity comes from code, never from the LLM).
#             draft = po_service.build_draft(product, analysis, reason)

#             # Persist it. The port always uses PO_PENDING_STATUS.
#             po_id = self._port.create_po_draft(
#                 draft.product_id,
#                 draft.supplier_id,
#                 draft.quantity,
#                 draft.reason,
#             )
#             return ToolResult(True, po_id)

#         except Exception:
#             # Missing supplier-product row, DB error, etc. -> report, do not crash.
#             log.exception(
#                 "failed to create PO draft for product %s", product.product_id
#             )
#             return ToolResult(False, error_code="DRAFT_WRITE_FAILED")