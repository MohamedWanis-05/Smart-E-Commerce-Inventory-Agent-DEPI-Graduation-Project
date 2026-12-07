"""
API tests against a real PostgreSQL database. Skipped unless TEST_DATABASE_URL
points at an EMPTY, disposable database (all its data is wiped):

    set TEST_DATABASE_URL=postgresql+psycopg://souq:souq_dev_password@localhost:5432/souq_test
    python -m unittest tests.test_api -v
"""
import os
import unittest
from datetime import datetime, timezone

TEST_URL = os.getenv("TEST_DATABASE_URL")


@unittest.skipUnless(TEST_URL, "TEST_DATABASE_URL not set")
class ApiTestCase(unittest.TestCase):
    TODAY = datetime(2026, 11, 27, 18, tzinfo=timezone.utc)

    @classmethod
    def setUpClass(cls):
        os.environ["DATABASE_URL"] = TEST_URL
        os.environ["PASSWORD_HASH_ITERATIONS"] = "1000"   # fast tests
        os.environ["INVENTORY_ENABLED"] = "false"          # no background scheduler
        from backend.app.core.config import get_settings
        from backend.app.db import session
        get_settings.cache_clear()
        session.get_engine.cache_clear()
        session.get_session_factory.cache_clear()

        from alembic import command
        from alembic.config import Config
        command.upgrade(Config("alembic.ini"), "head")

        from fastapi.testclient import TestClient
        from backend.app.main import create_app
        cls.client_cm = TestClient(create_app())
        cls.client = cls.client_cm.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)
        from backend.app.db.session import get_engine
        get_engine().dispose()

    def setUp(self):
        from backend.app.db.seed import reset, seed
        from backend.app.db.session import session_scope
        with session_scope() as db:
            reset(db)
            seed(db, today=self.TODAY)

    # -- helpers -------------------------------------------------------------
    def login(self, email="customer@souq.local", password="customer12345"):
        r = self.client.post("/api/v1/auth/login", json={"email": email, "password": password})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def admin(self):
        return self.login("admin@souq.local", "admin12345")

    def register(self, email="new@example.com"):
        r = self.client.post("/api/v1/auth/register",
                             json={"email": email, "password": "secret123", "full_name": "New"})
        self.assertEqual(r.status_code, 201, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def stock(self, product_id):
        return self.client.get(f"/api/v1/products/{product_id}").json()["stock_available"]


class AuthTests(ApiTestCase):
    def test_register_login_me(self):
        headers = self.register("Mixed@Example.com")
        me = self.client.get("/api/v1/auth/me", headers=headers).json()
        self.assertEqual((me["email"], me["role"]), ("mixed@example.com", "customer"))
        self.login("mixed@example.com", "secret123")

    def test_duplicate_email_is_409(self):
        self.register()
        r = self.client.post("/api/v1/auth/register",
                             json={"email": "new@example.com", "password": "secret123",
                                   "full_name": "Again"})
        self.assertEqual(r.status_code, 409)

    def test_bad_input_and_bad_credentials(self):
        r = self.client.post("/api/v1/auth/register",
                             json={"email": "not-an-email", "password": "short", "full_name": "x"})
        self.assertEqual(r.status_code, 422)
        r = self.client.post("/api/v1/auth/login",
                             json={"email": "customer@souq.local", "password": "wrong"})
        self.assertEqual(r.status_code, 401)

    def test_token_required_and_tampered_token_rejected(self):
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        r = self.client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.def.ghi"})
        self.assertEqual(r.status_code, 401)


class ProductTests(ApiTestCase):
    def test_list_filter_search_and_paginate(self):
        page = self.client.get("/api/v1/products").json()
        self.assertEqual(page["total"], 6)
        self.assertEqual(self.client.get("/api/v1/products?q=speaker").json()["total"], 1)
        cats = self.client.get("/api/v1/categories").json()
        slug = cats[0]["slug"]
        filtered = self.client.get(f"/api/v1/products?category={slug}").json()
        self.assertTrue(all(p["category"]["slug"] == slug for p in filtered["items"]))
        cheap = self.client.get("/api/v1/products?max_price=50").json()["items"]
        self.assertTrue(all(float(p["price"]) <= 50 for p in cheap))
        second = self.client.get("/api/v1/products?limit=2&offset=2").json()
        self.assertEqual([p["id"] for p in second["items"]], [3, 4])

    def test_detail_and_404(self):
        product = self.client.get("/api/v1/products/2").json()
        self.assertEqual(product["stock_available"], 9)
        self.assertEqual(self.client.get("/api/v1/products/999").status_code, 404)

    def test_admin_creates_and_hides_product(self):
        body = {"sku": "NEW-1", "name": "New Thing", "price": "19.99", "initial_stock": 15}
        self.assertEqual(self.client.post("/api/v1/products", json=body,
                                          headers=self.login()).status_code, 403)
        r = self.client.post("/api/v1/products", json=body, headers=self.admin())
        self.assertEqual(r.status_code, 201, r.text)
        pid = r.json()["id"]
        self.assertEqual((pid, r.json()["stock_available"]), (7, 15))
        self.assertEqual(self.client.post("/api/v1/products", json=body,
                                          headers=self.admin()).status_code, 409)

        r = self.client.patch(f"/api/v1/products/{pid}", json={"is_active": False},
                              headers=self.admin())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/products/{pid}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
