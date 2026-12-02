"""
purchase_order_service.py
=========================
WHAT THIS FILE DOES
    Business rules for purchase-order (PO) DRAFTS created by the Inventory Agent
    (Blueprint 6.5, UC-06). It decides IF a draft may be created and builds it.
    It can only ever produce status "pending_approval": approving, rejecting,
    sending or editing a PO is an admin-only API action and does not exist here
    on purpose.

PIPELINE
    StockAnalysis + ProductStockData
        -> check_draft_allowed()   severity high/critical? supplier linked? qty > 0?
        -> build_draft()           PODraftRequest (status fixed to "pending_approval")
        -> (agent writes it through InventoryDataPort.create_po_draft)
"""
from __future__ import annotations

from dataclasses import dataclass

from .inventory_service import ProductStockData, Severity, StockAnalysis

# The only status an agent-created PO can have. The admin then approves it
# (-> approved) or rejects it (-> cancelled) through the API (FR-6).
PO_PENDING_STATUS = "pending_approval"

# Only these severities trigger a PO draft (UC-06 trigger).
PO_TRIGGER_SEVERITIES = {Severity.HIGH, Severity.CRITICAL}


@dataclass(frozen=True)
class PODraftRequest:
    """Everything needed to write one draft PO line."""
    product_id: int
    supplier_id: int
    quantity: int
    reason: str
    status: str = PO_PENDING_STATUS   # fixed: agents can never create anything else


def check_draft_allowed(product: ProductStockData,
                        analysis: StockAnalysis) -> tuple[bool, str]:
    """Return (allowed, why_not). The reasons double as log messages."""
    if analysis.severity not in PO_TRIGGER_SEVERITIES:
        return False, "severity below high"
    if product.supplier_id is None:
        return False, "no linked supplier"          # Blueprint 6.5 guardrail
    if analysis.suggested_reorder_qty <= 0:
        return False, "computed quantity is zero"
    return True, ""


def build_draft(product: ProductStockData, analysis: StockAnalysis,
                reason: str) -> PODraftRequest:
    """Build the draft. Quantity comes from code; the LLM only supplied `reason`."""
    allowed, why = check_draft_allowed(product, analysis)
    if not allowed:
        raise ValueError(f"PO draft not allowed: {why}")
    assert product.supplier_id is not None  # guaranteed by check_draft_allowed
    return PODraftRequest(
        product_id=product.product_id,
        supplier_id=product.supplier_id,
        quantity=analysis.suggested_reorder_qty,
        reason=reason,
    )
