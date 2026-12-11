"""
Inventory review without an LLM (no API key): the deterministic rules path.
No network, no database.
"""
import unittest
from datetime import date

from backend.app.agents.inventory.agent import InventoryRunner
from backend.app.services.inventory_service import ProductStockData

TODAY = date(2026, 12, 1)


class MemoryPort:
    def __init__(self, products):
        self.products = products
        self.alerts, self.drafts = [], []

    def get_inventory_snapshot(self):
        return self.products

    def has_open_alert(self, product_id, severity):
        return any(a["product_id"] == product_id and a["severity"] == severity
                   for a in self.alerts)

    def create_alert(self, product_id, severity, reason, details):
        self.alerts.append({"product_id": product_id, "severity": severity})
        return len(self.alerts)

    def has_open_draft_po(self, product_id):
        return any(d["product_id"] == product_id for d in self.drafts)

    def create_po_draft(self, product_id, supplier_id, quantity, reason):
        self.drafts.append({"product_id": product_id, "quantity": quantity})
        return len(self.drafts)


def product(pid, on_hand, daily, supplier_id=1):
    return ProductStockData(product_id=pid, sku=f"SKU{pid}", name=f"Product {pid}",
                            quantity_on_hand=on_hand, quantity_reserved=0,
                            daily_sales=[daily] * 30, supplier_id=supplier_id,
                            lead_time_days=7, pack_size=5)


class RulesPathTests(unittest.TestCase):
    def test_low_stock_gets_alert_and_po_healthy_stock_does_not(self):
        port = MemoryPort([product(1, on_hand=5, daily=4), product(2, on_hand=500, daily=1)])
        report = InventoryRunner(port, None, today_fn=lambda: TODAY).run()

        self.assertEqual(report.status, "completed")
        self.assertEqual(report.products_checked, 2)
        self.assertEqual((report.alerts_created, report.drafts_created), (1, 1))
        self.assertEqual(port.alerts[0]["product_id"], 1)
        self.assertGreater(port.drafts[0]["quantity"], 0)

    def test_second_run_creates_no_duplicates(self):
        port = MemoryPort([product(1, on_hand=5, daily=4)])
        runner = InventoryRunner(port, None, today_fn=lambda: TODAY)
        runner.run()
        second = runner.run()
        self.assertEqual((second.alerts_created, second.drafts_created), (0, 0))

    def test_no_supplier_gets_alert_only(self):
        port = MemoryPort([product(1, on_hand=5, daily=4, supplier_id=None)])
        report = InventoryRunner(port, None, today_fn=lambda: TODAY).run()
        self.assertEqual((report.alerts_created, report.drafts_created), (1, 0))

    def test_missing_sales_history_is_reported(self):
        empty = product(1, on_hand=5, daily=0)
        empty = ProductStockData(**{**empty.__dict__, "daily_sales": []})
        report = InventoryRunner(MemoryPort([empty]), None, today_fn=lambda: TODAY).run()
        self.assertEqual(report.products_checked, 0)
        self.assertEqual(report.failed[0]["error_code"], "MISSING_SALES_DATA")


if __name__ == "__main__":
    unittest.main()
