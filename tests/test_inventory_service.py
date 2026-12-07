"""
test_inventory_service.py
=========================
Unit tests for pure inventory formulas.

Covers:
    - Sales velocity.
    - Reorder point.
    - Severity classification.
    - Days of cover.
    - Safety stock.
    - Stockout prediction.
    - Reorder quantity.
    - Full product analysis.

No DB, no LLM: these tests run in milliseconds.
"""

import math
import unittest
from datetime import date, timedelta

from backend.app.services import inventory_service as inv
from backend.app.services.inventory_service import (
    ProductStockData,
    Severity,
)

TODAY = date(2026, 11, 3)


class TestInventoryService(unittest.TestCase):

    # ---- TC-INV-01: velocity --------------------------------------------

    def test_velocity_90_units_in_30_days_is_3(self):
        result = inv.sales_velocity([3] * 30)

        self.assertEqual(result, 3.0)

    # ---- TC-INV-02: reorder point ---------------------------------------

    def test_reorder_point_example_from_blueprint(self):
        # velocity 3, lead time 5, safety stock 4 -> 3*5 + 4 = 19
        result = inv.reorder_point(3, 5, 4)

        self.assertEqual(result, 19)

    # ---- TC-INV-03: zero stock is critical ------------------------------

    def test_zero_available_is_critical(self):
        severity = inv.classify_severity(
            available=0,
            velocity=3,
            cover=0,
            lead_time_days=5,
            rop=19,
        )

        self.assertEqual(severity, Severity.CRITICAL)

    # ---- days of cover --------------------------------------------------

    def test_days_of_cover_infinite_when_no_sales(self):
        result = inv.days_of_cover(50, 0)

        self.assertTrue(math.isinf(result))

    def test_days_of_cover_normal(self):
        result = inv.days_of_cover(30, 3)

        self.assertEqual(result, 10)

    # ---- severity rules -------------------------------------------------

    def test_cover_below_lead_time_is_critical(self):
        # 10 units, 3 per day -> 3.3 days of cover < 5 days lead time
        result = inv.classify_severity(
            10, 3, 10 / 3, 5, rop=15
        )

        self.assertEqual(result, Severity.CRITICAL)

    def test_at_reorder_point_is_high(self):
        result = inv.classify_severity(
            30, 1, 30, 5, rop=30
        )

        self.assertEqual(result, Severity.HIGH)

    def test_within_20_percent_above_rop_is_low(self):
        result = inv.classify_severity(
            35, 1, 35, 5, rop=30
        )

        self.assertEqual(result, Severity.LOW)

    def test_healthy_stock_has_no_severity(self):
        result = inv.classify_severity(
            100, 1, 100, 5, rop=30
        )

        self.assertIsNone(result)

    # ---- safety stock ---------------------------------------------------

    def test_safety_stock_fallback_when_short_history(self):
        safety, low_confidence = inv.safety_stock(
            [3] * 10,
            velocity=3.0,
            lead_time_days=5,
        )

        self.assertTrue(low_confidence)
        self.assertAlmostEqual(safety, 0.10 * 3 * 5)

    def test_safety_stock_uses_sigma_with_enough_history(self):
        sales = [2, 4] * 15  # 30 days, standard deviation > 0

        safety, low_confidence = inv.safety_stock(
            sales,
            3.0,
            4,
        )

        self.assertFalse(low_confidence)
        self.assertGreater(safety, 0)

    # ---- stockout prediction -------------------------------------------

    def test_predicted_stockout_before_restock(self):
        depletion, early = inv.predict_stockout(
            cover=3.0,
            lead_time_days=5,
            today=TODAY,
        )

        self.assertEqual(
            depletion,
            TODAY + timedelta(days=3),
        )
        self.assertTrue(early)

    def test_no_prediction_when_velocity_zero(self):
        result = inv.predict_stockout(
            math.inf,
            5,
            TODAY,
        )

        self.assertEqual(result, (None, False))

    # ---- reorder quantity ----------------------------------------------

    def test_reorder_quantity_rounds_up_to_pack_size(self):
        # 6/day * (5+7) + 3 - 4 = 71
        # Rounded up to pack of 10 = 80
        result = inv.suggested_reorder_quantity(
            6,
            5,
            7,
            3,
            4,
            pack_size=10,
        )

        self.assertEqual(result, 80)

    def test_reorder_quantity_zero_when_stock_is_plenty(self):
        result = inv.suggested_reorder_quantity(
            1,
            5,
            7,
            2,
            500,
        )

        self.assertEqual(result, 0)

    # ---- full analysis (Blueprint example P-310) -----------------------

    def test_blueprint_example_p310_is_critical(self):
        product = ProductStockData(
            310,
            "P-310",
            "Quiet Mech 75",
            quantity_on_hand=4,
            quantity_reserved=0,
            daily_sales=[6] * 30,
            supplier_id=1,
            lead_time_days=5,
        )

        analysis = inv.analyze_product(product, TODAY)

        self.assertEqual(analysis.available, 4)
        self.assertEqual(analysis.velocity, 6.0)
        self.assertEqual(analysis.severity, Severity.CRITICAL)
        self.assertTrue(analysis.stockout_before_restock)
        self.assertGreater(analysis.suggested_reorder_qty, 0)

    def test_missing_sales_data_raises(self):
        product = ProductStockData(
            1,
            "X",
            "X",
            5,
            0,
            daily_sales=[],
        )

        with self.assertRaises(inv.MissingSalesDataError):
            inv.analyze_product(product, TODAY)

    def test_zero_sales_not_flagged_unless_stock_zero(self):
        healthy_product = ProductStockData(
            1,
            "X",
            "X",
            5,
            0,
            daily_sales=[0] * 30,
            lead_time_days=5,
        )

        empty_product = ProductStockData(
            2,
            "Y",
            "Y",
            0,
            0,
            daily_sales=[0] * 30,
            lead_time_days=5,
        )

        healthy_analysis = inv.analyze_product(
            healthy_product,
            TODAY,
        )

        empty_analysis = inv.analyze_product(
            empty_product,
            TODAY,
        )

        self.assertIsNone(healthy_analysis.severity)
        self.assertEqual(
            empty_analysis.severity,
            Severity.CRITICAL,
        )


if __name__ == "__main__":
    unittest.main()