"""
Integration tests for the PostgreSQL layer. Skipped unless TEST_DATABASE_URL
points at an EMPTY, disposable database (all its data is wiped):

    docker compose up -d postgres
    docker exec souq-postgres createdb -U souq souq_test
    set TEST_DATABASE_URL=postgresql+psycopg://souq:souq_dev_password@localhost:5432/souq_test
    python -m unittest tests.test_db -v
"""
import os
import unittest
from datetime import date, datetime, timezone

TEST_URL = os.getenv("TEST_DATABASE_URL")


@unittest.skipUnless(TEST_URL, "TEST_DATABASE_URL not set")
class TestDatabase(unittest.TestCase):
    TODAY = datetime(2026, 11, 27, 18, tzinfo=timezone.utc)

    @classmethod
    def setUpClass(cls):
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        os.environ["DATABASE_URL"] = TEST_URL
        from backend.app.core.config import get_settings
        get_settings.cache_clear()
        command.upgrade(Config("alembic.ini"), "head")

        cls.engine = create_engine(TEST_URL)
        cls.factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        from backend.app.db.seed import reset, seed
        from backend.app.db.session import session_scope
        with session_scope(self.factory) as db:
            reset(db)
            self.counts = seed(db, today=self.TODAY)

    def port(self):
        from backend.app.db.inventory_port import PostgresInventoryPort
        return PostgresInventoryPort(self.factory, today_fn=lambda: self.TODAY.date())

    def test_seed_matches_catalog(self):
        self.assertEqual(self.counts["products"], 6)
        self.assertEqual(self.counts["categories"], 4)

    def test_snapshot_reads_stock_sales_and_supplier(self):
        snapshot = {p.product_id: p for p in self.port().get_inventory_snapshot()}
        self.assertEqual(len(snapshot), 6)
        low = snapshot[2]
        self.assertEqual(low.quantity_on_hand, 9)
        self.assertEqual(len(low.daily_sales), 30)          # full 30-day window
        self.assertGreater(sum(low.daily_sales), 0)
        self.assertIsNotNone(low.supplier_id)
        self.assertEqual((low.lead_time_days, low.pack_size), (7, 5))

    def test_agent_cycle_writes_alerts_and_drafts_once(self):
        from sqlalchemy import func, select
        from backend.app.agents.inventory.agent import InventoryAgent
        from backend.app.agents.inventory.tools import InventoryTools
        from backend.app.models import PurchaseOrder, StockAlert

        agent = InventoryAgent(InventoryTools(self.port(),
                                              today_fn=lambda: self.TODAY.date()), None)
        first = agent.run_cycle()
        second = agent.run_cycle()
        self.assertGreaterEqual(first.alerts_created, 2)
        self.assertGreaterEqual(first.drafts_created, 2)
        self.assertEqual((second.alerts_created, second.drafts_created), (0, 0))

        with self.factory() as db:
            statuses = set(db.scalars(select(PurchaseOrder.status)))
            self.assertEqual(statuses, {"pending_approval"})
            self.assertEqual(db.scalar(select(func.count()).select_from(StockAlert)),
                             first.alerts_created)

    def test_only_one_open_alert_per_product_and_severity(self):
        from sqlalchemy.exc import IntegrityError
        port = self.port()
        port.create_alert(1, "high", "test", {})
        with self.assertRaises(IntegrityError):
            port.create_alert(1, "high", "duplicate", {})

    def test_product_without_sales_has_empty_history(self):
        from backend.app.db.session import session_scope
        from backend.app.models import InventoryTransaction
        with session_scope(self.factory) as db:
            db.query(InventoryTransaction).filter_by(product_id=4, reason="sale").delete()
        snapshot = {p.product_id: p for p in self.port().get_inventory_snapshot()}
        self.assertEqual(snapshot[4].daily_sales, [])


if __name__ == "__main__":
    unittest.main()
