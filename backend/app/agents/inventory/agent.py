"""
agent.py (Inventory Agent)
==========================
WHAT THIS FILE DOES
    The Inventory Agent's workflow (Blueprint 6.5, UC-05, UC-06, workflows 9.8-9.10).
    It runs on a schedule (or when an admin asks) with NO user message.

PIPELINE (run_cycle)
    1. get_inventory_snapshot        read all products
    2. analyze_stock (per product)   deterministic math -> severity, qty, dates
    3. write the reason text         LLM if available, else template
       + guardrail                   LLM text may not contain numbers we did not give it
    4. create_alert                  for every product with a severity
    5. create_po_draft               only for high / critical AND a linked supplier
    6. return a CycleReport          counts + warnings, shown on the admin dashboard

WHERE THE LLM IS USED
    ONLY in step 3 (wording). Quantities, severities and dates come from code.
    If the LLM fails or lies about numbers we fall back to the template.
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from typing import Callable

from . import prompts
from ...services.inventory_service import ProductStockData, StockAnalysis
from .tools import ALLOWED_TOOLS, InventoryTools, ToolResult

log = logging.getLogger("inventory_agent")

# A reason writer takes (system_prompt, user_prompt) and returns text.
# In production it wraps the LLM client wrapper (15s timeout, one retry).
LLMCall = Callable[[str, str], str]


@dataclass
class CycleReport:
    """Summary of one agent run (what the dashboard / logs show)."""
    products_checked: int = 0
    alerts_created: int = 0
    drafts_created: int = 0
    skipped: list[str] = field(default_factory=list)    # data-quality warnings
    errors: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Reason text: deterministic template + optional LLM + guardrail
# --------------------------------------------------------------------------
def template_reason(product: ProductStockData, a: StockAnalysis) -> str:
    """Plain-text facts. Used as the fallback AND as the 'allowed numbers' source."""
    cover = "no recent sales" if math.isinf(a.days_of_cover) \
        else f"{a.days_of_cover:.1f} days of cover"
    text = (f"{product.name} (SKU {product.sku}): {a.available} units available, "
            f"selling {a.velocity:.1f} units per day, {cover}. "
            f"Reorder point is {a.reorder_point} and supplier lead time is "
            f"{a.lead_time_days} days.")
    if a.predicted_stockout_date and a.stockout_before_restock:
        text += (f" Predicted stockout on {a.predicted_stockout_date.isoformat()}, "
                 f"before a restock could arrive.")
    if a.low_confidence:
        text += " Low confidence: less than 14 days of sales history."
    return text


_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def numbers_are_grounded(llm_text: str, facts_text: str) -> bool:
    """Guardrail: every number in the LLM text must already appear in the facts."""
    return set(_NUMBER.findall(llm_text)) <= set(_NUMBER.findall(facts_text))


def write_reason(product: ProductStockData, a: StockAnalysis,
                 llm_call: LLMCall | None) -> str:
    """Return the human-readable reason, never failing."""
    facts = template_reason(product, a)
    if llm_call is None:
        return facts
    try:
        text = llm_call(prompts.REASON_SYSTEM_PROMPT,
                        prompts.build_reason_user_prompt(facts)).strip()
    except Exception:                       # timeout, rate limit, network...
        log.warning("LLM failed for product %s, using template", product.product_id)
        return facts
    if not text or not numbers_are_grounded(text, facts):
        log.warning("LLM reason rejected for product %s, using template",
                    product.product_id)
        return facts
    return text


# --------------------------------------------------------------------------
# The agent
# --------------------------------------------------------------------------
class InventoryAgent:
    def __init__(self, tools: InventoryTools, llm_call: LLMCall | None = None):
        self._tools = tools
        self._llm_call = llm_call

    def _call(self, name: str, **kwargs) -> ToolResult:
        """Single entry point for tools: enforces the allow-list (Blueprint 10)."""
        if name not in ALLOWED_TOOLS:
            raise PermissionError(f"tool '{name}' is not allowed for the Inventory Agent")
        return getattr(self._tools, name)(**kwargs)

    def run_cycle(self) -> CycleReport:
        report = CycleReport()

        # Step 1: read the snapshot.
        snap = self._call("get_inventory_snapshot")
        if not snap.ok:
            report.errors.append(snap.error_code or "UNKNOWN")
            return report

        for product in snap.data:
            report.products_checked += 1

            # Step 2: deterministic analysis.
            res = self._call("analyze_stock", product=product)
            if not res.ok:                          # UC-05 E1: skip + warn
                report.skipped.append(f"{product.product_id}: {res.error_code}")
                log.warning("skipped product %s: %s", product.product_id, res.error_code)
                continue
            analysis: StockAnalysis = res.data
            if analysis.severity is None:           # healthy product, nothing to do
                continue

            # Step 3: wording (LLM or template).
            reason = write_reason(product, analysis, self._llm_call)

            # Step 4: alert.
            if self._call("create_alert", product=product, analysis=analysis,
                          reason=reason).ok:
                report.alerts_created += 1

            # Step 5: PO draft (the tool re-checks severity + supplier + quantity).
            draft = self._call("create_po_draft", product=product, analysis=analysis,
                               reason=reason)
            if draft.ok:
                report.drafts_created += 1
            elif draft.error_code and "no linked supplier" in draft.error_code:
                # Blueprint 9.10: no supplier => alert only, but tell the admin.
                report.skipped.append(
                    f"{product.product_id}: alert only, no linked supplier")

        return report
