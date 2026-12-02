"""
test_inventory_agent.py
=======================
Tests the Inventory Agent end to end against an IN-MEMORY fake of the data
port (no PostgreSQL, no real LLM).

Covers:
    - Alert and purchase order draft creation.
    - Missing data skipping.
    - No-supplier rule.
    - Duplicate protection.
    - LLM guardrail.
    - Tool allow-list (Blueprint 11.3: zero unauthorized writes).

PIPELINE:
    FakePort -> InventoryTools -> InventoryAgent.run_cycle()
    -> Assert on stored alerts / drafts and the CycleReport.
"""

import unittest
from datetime import date

from backend.app.agents.inventory.agent import (
    InventoryAgent,
    numbers_are_grounded,
    template_reason,
)
from backend.app.agents.inventory.tools import InventoryTools
from backend.app.services.purchase_order_service import PO_PENDING_STATUS
from backend.app.services.inventory_service import (
    ProductStockData,
    analyze_product,
)

TODAY = date(2026, 11, 3)


class FakePort:
    """Minimal in-memory implementation of InventoryDataPort."""

    def __init__(self, products):
        self.products = products
        self.alerts = []
        self.drafts = []

    def get_inventory_snapshot(self):
        return self.products

    def has_open_alert(self, product_id, severity):
        return any(
            alert["product_id"] == product_id
            and alert["severity"] == severity
            for alert in self.alerts
        )

    def create_alert(self, product_id, severity, reason, details):
        self.alerts.append({
            "product_id": product_id,
            "severity": severity,
            "reason": reason,
            "details": details,
        })
        return len(self.alerts)

    def has_open_draft_po(self, product_id):
        return any(
            draft["product_id"] == product_id
            for draft in self.drafts
        )

    def create_po_draft(self, product_id, supplier_id, quantity, reason):
        self.drafts.append({
            "product_id": product_id,
            "supplier_id": supplier_id,
            "quantity": quantity,
            "reason": reason,
            "status": PO_PENDING_STATUS,
        })
        return len(self.drafts)


def make_agent(products, llm=None):
    """Create a fake data port and an Inventory Agent."""
    port = FakePort(products)
    agent = InventoryAgent(
        InventoryTools(port, today_fn=lambda: TODAY),
        llm,
    )
    return port, agent


LOW = ProductStockData(
    310,
    "P-310",
    "Quiet Mech 75",
    4,
    0,
    [6] * 30,
    supplier_id=1,
    lead_time_days=5,
)

HEALTHY = ProductStockData(
    1,
    "P-1",
    "Mouse",
    900,
    0,
    [1] * 30,
    supplier_id=1,
    lead_time_days=5,
)


class TestInventoryAgent(unittest.TestCase):

    def test_low_stock_creates_alert_and_draft(self):
        port, agent = make_agent([LOW, HEALTHY])

        report = agent.run_cycle()

        self.assertEqual(report.alerts_created, 1)
        self.assertEqual(report.drafts_created, 1)
        self.assertEqual(port.drafts[0]["status"], "pending_approval")
        self.assertGreater(port.drafts[0]["quantity"], 0)

    def test_missing_sales_data_is_skipped_with_warning(self):
        bad = ProductStockData(
            2, "P-2", "Ghost", 5, 0, daily_sales=[]
        )
        port, agent = make_agent([bad])

        report = agent.run_cycle()

        self.assertEqual(report.alerts_created, 0)
        self.assertIn("MISSING_SALES_DATA", report.skipped[0])

    def test_no_supplier_means_alert_only(self):
        no_supplier = ProductStockData(
            3, "P-3", "Orphan", 0, 0, [2] * 30
        )
        port, agent = make_agent([no_supplier])

        report = agent.run_cycle()

        self.assertEqual(report.alerts_created, 1)
        self.assertEqual(report.drafts_created, 0)
        self.assertFalse(port.drafts)

    def test_running_twice_does_not_duplicate(self):
        port, agent = make_agent([LOW])

        agent.run_cycle()
        agent.run_cycle()

        self.assertEqual(len(port.alerts), 1)
        self.assertEqual(len(port.drafts), 1)

    def test_llm_text_with_invented_numbers_is_rejected(self):
        def lying_llm(system_prompt, user_prompt):
            return "Only 999 units left, order 5000 now."

        port, agent = make_agent([LOW], llm=lying_llm)

        agent.run_cycle()

        expected_reason = template_reason(
            LOW,
            analyze_product(LOW, TODAY),
        )

        self.assertEqual(
            port.alerts[0]["reason"],
            expected_reason,
        )

    def test_llm_failure_falls_back_to_template(self):
        def failing_llm(system_prompt, user_prompt):
            raise TimeoutError

        port, agent = make_agent([LOW], llm=failing_llm)

        report = agent.run_cycle()

        self.assertEqual(report.alerts_created, 1)

    def test_grounded_llm_text_is_accepted(self):
        facts = template_reason(
            LOW,
            analyze_product(LOW, TODAY),
        )

        result = numbers_are_grounded(
            "Quiet Mech 75 has 4 units left.",
            facts,
        )

        self.assertTrue(result)

    def test_agent_cannot_call_approve_tool(self):
        _, agent = make_agent([LOW])

        with self.assertRaises(PermissionError):
            agent._call("approve_purchase_order", po_id=1)

    def test_snapshot_failure_is_reported_not_raised(self):
        port, agent = make_agent([LOW])

        def failing_snapshot():
            raise RuntimeError("db")

        port.get_inventory_snapshot = failing_snapshot

        report = agent.run_cycle()

        self.assertEqual(
            report.errors,
            ["SNAPSHOT_UNAVAILABLE"],
        )


if __name__ == "__main__":
    unittest.main()