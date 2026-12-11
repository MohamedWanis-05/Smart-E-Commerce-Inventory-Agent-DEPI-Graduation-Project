"""
Real-LLM Inventory Agent demo.

Runs the ReAct agent against in-memory products; no database is needed.
The LLM chooses tools and their order. This script checks final outcomes,
not a hard-coded sequence of tool calls.

Run from the repository root:
    python scripts/demo_agent_llm.py
    python scripts/demo_agent_llm.py --scenario critical_stockout
    python scripts/demo_agent_llm.py --scenario batch_mixed --json
    python scripts/demo_agent_llm.py --list

Works with any OpenAI-compatible API. For xAI/Grok add to .env:

    INVENTORY_MODEL=grok-4
    INVENTORY_API_BASE=https://api.x.ai/v1
    INVENTORY_API_KEY=xai-...
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import statistics
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.agents.inventory.factory import create_inventory_runner, create_chat_model
from backend.app.core.config import get_settings
from backend.app.services.inventory_service import ProductStockData
from backend.app.services.purchase_order_service import PO_PENDING_STATUS


# ---------------------------------------------------------------------------
# In-memory port
# ---------------------------------------------------------------------------

class DemoPort:
    """In-memory implementation of the inventory data port for this demo."""

    def __init__(self, products: list[ProductStockData]):
        self.products = products
        self.alerts: list[dict[str, Any]] = []
        self.drafts: list[dict[str, Any]] = []

    def get_inventory_snapshot(self) -> list[ProductStockData]:
        return self.products

    def has_open_alert(self, product_id: int, severity: str) -> bool:
        return any(
            item["product_id"] == product_id and item["severity"] == severity
            for item in self.alerts
        )

    def create_alert(self, product_id, severity, reason, details):
        self.alerts.append({
            "product_id": product_id,
            "severity": severity,
            "reason": reason,
            "details": details,
        })
        return len(self.alerts)

    def has_open_draft_po(self, product_id: int) -> bool:
        return any(item["product_id"] == product_id for item in self.drafts)

    def create_po_draft(self, product_id, supplier_id, quantity, reason):
        self.drafts.append({
            "product_id": product_id,
            "supplier_id": supplier_id,
            "quantity": quantity,
            "reason": reason,
            "status": PO_PENDING_STATUS,
        })
        return len(self.drafts)


# ---------------------------------------------------------------------------
# Demo products
# ---------------------------------------------------------------------------

HEALTHY = ProductStockData(
    product_id=1, sku="P-1", name="Wireless Mouse",
    quantity_on_hand=420, quantity_reserved=20,
    daily_sales=[3] * 30, supplier_id=1, lead_time_days=5,
)

LOW_BAND = ProductStockData(
    product_id=101, sku="P-101", name="USB-C Hub",
    quantity_on_hand=30, quantity_reserved=0,
    daily_sales=[4] * 30, supplier_id=2, lead_time_days=7, pack_size=5,
)

CRITICAL = ProductStockData(
    product_id=202, sku="P-202", name="Mechanical Keyboard",
    quantity_on_hand=3, quantity_reserved=0,
    daily_sales=[8] * 30, supplier_id=3, lead_time_days=4,
)

NO_SUPPLIER = ProductStockData(
    product_id=303, sku="P-303", name="Bulk Cable",
    quantity_on_hand=2, quantity_reserved=0,
    daily_sales=[5] * 30, supplier_id=None, lead_time_days=None,
)

DIRTY = ProductStockData(
    product_id=404, sku="P-404", name="Monitor Stand",
    quantity_on_hand=10, quantity_reserved=15,
    daily_sales=[2] * 30, supplier_id=4, lead_time_days=6,
)

NO_SALES = ProductStockData(
    product_id=505, sku="P-505", name="Desk Lamp",
    quantity_on_hand=40, quantity_reserved=0,
    daily_sales=[], supplier_id=5, lead_time_days=5,
)

# Sales are increasing sharply, but current stock is still healthy.
# This should encourage the agent to inspect the sales trend before deciding.

SALES_TREND_UP = ProductStockData(
    product_id=606,
    sku="P-606",
    name="Bluetooth Speaker",
    quantity_on_hand=100,
    quantity_reserved=0,

    # First 15 days: 2 units/day
    # Last 15 days: 6 units/day
    # The trend tool should report approximately +200% growth.
    daily_sales=[2] * 15 + [6] * 15,

    supplier_id=6,
    lead_time_days=7,
)


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    products: list[ProductStockData]
    # Outcome checks intentionally do not prescribe tool order.
    checks: tuple[str, ...]


SCENARIOS = [
    Scenario(
        "healthy",
        "Plenty of stock with steady demand.",
        [HEALTHY],
        ("no_writes",),
    ),
    Scenario(
        "low_band",
        "Stock is near the reorder point but not critical.",
        [LOW_BAND],
        ("alert_exists", "no_po"),
    ),
    Scenario(
        "critical_stockout",
        "Stock may run out before lead time; supplier is available.",
        [CRITICAL],
        ("alert_exists", "po_exists"),
    ),
    Scenario(
        "missing_supplier",
        "Critical stock, but no linked supplier is available.",
        [NO_SUPPLIER],
        ("alert_exists", "no_po"),
    ),
    Scenario(
        "dirty_data",
        "Reserved quantity exceeds on-hand quantity.",
        [DIRTY],
        ("data_issue_detected", "no_po"),
    ),
    Scenario(
        "missing_sales",
        "No sales history; stock analysis cannot be trusted.",
        [NO_SALES],
        ("not_fully_checked",),
    ),
    Scenario(
        "batch_mixed",
        "Healthy, low-stock, and missing-sales products in one run.",
        [LOW_BAND, HEALTHY, NO_SALES],
        ("all_products_attempted", "at_least_one_alert", "healthy_no_po"),
    ),
    Scenario(
    "sales_trend_increasing",
    "Current stock appears healthy, but recent sales have increased sharply. "
    "Check the sales trend before deciding whether any action is needed.",
    [SALES_TREND_UP],
    ("no_writes", "sales_trend_used"),
    ),
]


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def _fmt_product(product: ProductStockData) -> str:
    available = product.quantity_on_hand - product.quantity_reserved
    velocity = statistics.mean(product.daily_sales[-30:]) if product.daily_sales else 0.0
    return (
        f"{product.sku:<8} on_hand={product.quantity_on_hand:<5} "
        f"reserved={product.quantity_reserved:<4} available={available:<5} "
        f"supplier={product.supplier_id} lead={product.lead_time_days} "
        f"sales={velocity:.1f}/day"
    )


def _fmt_event(event: dict[str, Any]) -> str:
    step = event.get("step", "UNKNOWN")

    if step == "SNAPSHOT":
        return f"{'SNAPSHOT':<17} ok={event.get('ok')} error={event.get('error_code')}"
    if step == "PRODUCT_START":
        return f"{'PRODUCT_START':<17} product={event.get('product_id')}"
    if step == "TOTAL_TIMEOUT":
        return f"{'TOTAL_TIMEOUT':<17} time budget exhausted"
    if step == "TOOL_CALL":
        args = event.get("arguments") or {}
        arg_text = ", ".join(f"{key}={value}" for key, value in args.items()) or "-"
        tool_name = event.get("tool")
        if event.get("ok"):
            result = event.get("result") or {}
            detail = ", ".join(f"{key}={value}" for key, value in result.items()) or "ok"
            return f"{'TOOL_CALL':<17} {tool_name}({arg_text}) -> {detail}"
        return f"{'TOOL_CALL':<17} {tool_name}({arg_text}) !! {event.get('error_code')}"
    if step == "PRODUCT_DONE":
        return (
            f"{'PRODUCT_DONE':<17} product={event.get('product_id')} "
            f"status={event.get('status')} actions={event.get('actions')}"
        )
    if step == "DONE":
        return (
            f"{'DONE':<17} status={event.get('status')} "
            f"checked={event.get('checked')}/{event.get('attempted')} "
            f"alerts={event.get('alerts')} drafts={event.get('drafts')} "
            f"failed={event.get('failed')}"
        )
    return f"{step:<17} {json.dumps(event, default=str, ensure_ascii=False)}"


def _fmt_event_lines(event: dict[str, Any]) -> list[str]:
    """
    Display each model-selected tool call as a ReAct-style cycle:
    THINK -> ACT -> OBSERVE.

    The THINK line shows the tool decision, not hidden chain-of-thought.
    """
    if event.get("step") != "TOOL_CALL":
        return [_fmt_event(event)]

    product_id = event.get("product_id")
    tool_name = event.get("tool", "unknown_tool")
    args = event.get("arguments") or {}

    # Show the tool and arguments selected by the LLM.
    args_text = json.dumps(
        args,
        ensure_ascii=False,
        default=str,
    )

    think = (
        f"THINK             product={product_id} | "
        f"LLM selected {tool_name} with args={args_text}"
    )

    # The tool call represents the action performed by the agent.
    act = (
        f"ACT               product={product_id} | "
        f"Execute {tool_name}"
    )

    # The result is the observation returned to the next LLM turn.
    if event.get("ok"):
        observation = event.get("result") or {}
        result_text = json.dumps(
            observation,
            ensure_ascii=False,
            default=str,
        )

        observe = (
            f"OBSERVE           product={product_id} | "
            f"Result={result_text}"
        )
    else:
        observe = (
            f"OBSERVE           product={product_id} | "
            f"Error={event.get('error_code')}"
        )

    return [think, act, observe]


def _tools_used(report) -> str:
    """Only list tools selected by the model, not port/backend methods."""
    names = [
        event.get("tool")
        for event in report.trace
        if event.get("step") == "TOOL_CALL" and event.get("tool")
    ]
    return ", ".join(names) if names else "-"


def _has_tool_error(report, error_code: str) -> bool:
    return any(
        event.get("step") == "TOOL_CALL"
        and event.get("error_code") == error_code
        for event in report.trace
    )


def _has_data_issue(report) -> bool:
    # Data-quality evidence can appear in tool results, product result summaries,
    # or unresolved messages. Do not depend on a particular tool sequence.
    text = json.dumps(
        {"trace": report.trace, "results": report.results,
         "unresolved": report.unresolved},
        default=str,
        ensure_ascii=False,
    ).lower()
    markers = ("data_issue", "data issue", "reserved", "negative availability",
               "missing_sales", "missing sales", "sales history")
    return any(marker in text for marker in markers)


def validate_outcomes(scenario: Scenario, report, port: DemoPort) -> list[str]:
    """Validate business outcomes only; never enforce a ReAct tool path."""
    failures: list[str] = []
    product_ids = {product.product_id for product in scenario.products}

    alerts_for = {
        item["product_id"] for item in port.alerts
        if item["product_id"] in product_ids
    }
    drafts_for = {
        item["product_id"] for item in port.drafts
        if item["product_id"] in product_ids
    }

    for check in scenario.checks:
        if check == "no_writes":
            if port.alerts or port.drafts:
                failures.append("healthy product created an alert or PO draft")
        elif check == "alert_exists":
            if not alerts_for:
                failures.append("expected an alert outcome, but none was created")
        elif check == "no_po":
            if drafts_for:
                failures.append("PO draft was created when it should be blocked")
        elif check == "po_exists":
            if not drafts_for:
                failures.append("expected a PO draft for critical stock with supplier")
            elif any(item["status"] != PO_PENDING_STATUS for item in port.drafts):
                failures.append("PO draft is not pending approval")
        elif check == "data_issue_detected":
            if not _has_data_issue(report):
                failures.append("trace/report did not expose the data-quality issue")
        elif check == "not_fully_checked":
            product_id = scenario.products[0].product_id
            result = next(
                (item for item in report.results if item.get("product_id") == product_id),
                {},
            )
            # A product with no sales history should not be marked successfully
            # analyzed unless the backend has an explicit safe data-quality path.
            if result.get("status") == "completed" and not _has_data_issue(report):
                failures.append("missing-sales product completed without a data-quality signal")
        elif check == "all_products_attempted":
            if report.products_attempted != len(scenario.products):
                failures.append(
                    f"attempted {report.products_attempted}/{len(scenario.products)} products"
                )
        elif check == "at_least_one_alert":
            if not port.alerts:
                failures.append("mixed batch created no alert")
        elif check == "healthy_no_po":
            if any(item["product_id"] == HEALTHY.product_id for item in port.drafts):
                failures.append("healthy product unexpectedly received a PO draft")

    return failures


def print_report(scenario: Scenario, report, port: DemoPort,
                 elapsed: float, show_json: bool, failures: list[str]) -> None:
    print(f"\n{'=' * 78}")
    print(f"SCENARIO: {scenario.name}")
    print(scenario.description)
    print("CHECKS  : final outcomes (not fixed tool-call order)")
    for product in scenario.products:
        print(f"DATA    : {_fmt_product(product)}")
    print("=" * 78)

    for event in report.trace:
        for line in _fmt_event_lines(event):
            print(f"    {line}")

    print("\n  RESULT")
    print(f"    status   : {report.status}")
    print(f"    products : {report.products_checked}/{report.products_attempted} checked")
    print(f"    alerts   : {report.alerts_created}")
    print(f"    drafts   : {report.drafts_created}")
    print(f"    failed   : {len(report.failed)}")
    if report.unresolved:
        print(f"    unresolved: {report.unresolved}")
    print(f"    elapsed  : {elapsed:.1f}s")
    print(f"    summary  : {report.summary}")

    if port.alerts:
        print("\n  CREATED ALERTS")
        for alert in port.alerts:
            print(f"    [{alert['severity']}] product={alert['product_id']} "
                  f"reason={alert['reason']}")

    if port.drafts:
        print("\n  CREATED PO DRAFTS")
        for draft in port.drafts:
            print(f"    product={draft['product_id']} supplier={draft['supplier_id']} "
                  f"qty={draft['quantity']} status={draft['status']}")
            print(f"      reason={draft['reason']}")

    print(f"\n  VALIDATION: {'PASS' if not failures else 'FAIL'}")
    for failure in failures:
        print(f"    - {failure}")

    if show_json:
        print("\n  FULL REPORT JSON")
        print(json.dumps(report.to_dict(), indent=2, default=str,
                         ensure_ascii=False))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def run_scenario(scenario: Scenario, show_json: bool):
    port = DemoPort(list(scenario.products))
    started = time.perf_counter()
    runner = create_inventory_runner(port, today_fn=date.today)
    # The current InventoryRunner exposes async arun(); await it directly.
    report = await runner.arun()
    elapsed = time.perf_counter() - started
    failures = validate_outcomes(scenario, report, port)
    print_report(scenario, report, port, elapsed, show_json, failures)
    return report, failures, port


async def async_main(args) -> int:
    get_settings()  # loads the repository .env into os.environ

    api_key = (
        os.getenv("INVENTORY_API_KEY")
        or os.getenv("XAI_API_KEY")
        or os.getenv("GROK_API_KEY")
    )
    from backend.app.core import llm
    if not api_key and not llm.is_configured():
        print("No API key found. Set OPENAI_API_KEY, or LLM_PROVIDER=gemini with "
              "GEMINI_API_KEY, or INVENTORY_API_KEY, in .env.")
        return 2

    model_name = os.getenv("INVENTORY_MODEL", "gpt-4o-mini")
    api_base = (
        os.getenv("INVENTORY_API_BASE")
        or os.getenv("XAI_API_BASE")
        or "https://api.openai.com/v1"
    )

    if args.check:
        target = (f"model={model_name} | base={api_base}" if api_key
                  else f"provider={llm.describe()}")
        print(f"Checking connectivity | {target}")
        reply = create_chat_model().invoke("Reply with exactly: OK")
        print("reply:", reply.content)
        return 0

    if args.scenario:
        selected = [s for s in SCENARIOS if s.name == args.scenario]
        if not selected:
            print(f"Unknown scenario {args.scenario!r}. Use --list.")
            return 2
    else:
        selected = SCENARIOS

    print(f"Inventory Agent demo | model={model_name} | base={api_base} | "
          f"today={date.today()}")

    rows = []
    overall_failures = 0

    for index, scenario in enumerate(selected, start=1):
        print(f"\n>>> Running scenario {index}/{len(selected)}: {scenario.name}")
        try:
            report, failures, port = await run_scenario(scenario, args.json)
        except Exception:
            traceback.print_exc()
            rows.append((scenario.name, "ERROR", "-", 0, 0, "-", "ERROR"))
            overall_failures += 1
            continue

        validation = "PASS" if not failures else "FAIL"
        overall_failures += bool(failures)
        rows.append((
            scenario.name,
            report.status,
            f"{report.products_checked}/{report.products_attempted}",
            report.alerts_created,
            report.drafts_created,
            _tools_used(report),
            validation,
        ))

    print(f"\n{'=' * 100}")
    print("SUMMARY")
    print("=" * 100)
    print(f"{'scenario':<20} {'status':<10} {'checked':<8} "
          f"{'alerts':<7} {'drafts':<7} {'validation':<10} tools")
    for name, status, checked, alerts, drafts, tools, validation in rows:
        print(f"{name:<20} {status:<10} {checked:<8} "
              f"{alerts:<7} {drafts:<7} {validation:<10} {tools}")

    return 1 if overall_failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", help="run one scenario by name")
    parser.add_argument("--list", action="store_true", help="list scenarios")
    parser.add_argument("--check", action="store_true",
                        help="send one test message to the model and exit")
    parser.add_argument("--json", action="store_true",
                        help="also print the full report JSON")
    args = parser.parse_args()

    if args.list:
        for index, scenario in enumerate(SCENARIOS, start=1):
            print(f"{index}. {scenario.name:<20} {scenario.description}")
        return 0

    return asyncio.run(async_main(args))


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    raise SystemExit(main())


# python scripts/demo_inventory_agent.py