"""
End-to-end tests: a real browser drives the storefront against the real API
and PostgreSQL. They cover the three scenarios of the demo:

    1. A customer finds a product, signs in at checkout and places an order.
    2. The customer asks the assistant about the order, then returns it.
    3. Stock runs low, the Inventory Agent drafts a purchase order, the admin
       approves it and receives the goods.

Skipped unless E2E_BASE_URL is set. The database must be freshly seeded
(python -m backend.app.db.seed --reset) because the tests check stock numbers.

    # terminal 1: API (no API key needed: the agents run in local mode)
    set INVENTORY_ENABLED=false
    python -m uvicorn backend.app.main:app --port 8000
    # terminal 2: storefront
    npm run dev
    # terminal 3
    pip install playwright && python -m playwright install chromium
    set E2E_BASE_URL=http://127.0.0.1:5173
    python -m unittest tests.e2e.test_storefront -v

E2E_CHROME=/path/to/chrome uses an installed Chrome instead of Playwright's.
E2E_SCREENSHOTS=folder saves a screenshot after each scenario.
"""
import json
import os
import re
import unittest
import urllib.request

BASE = os.getenv("E2E_BASE_URL", "").rstrip("/")
CUSTOMER = ("customer@souq.local", "customer12345")
ADMIN = ("admin@souq.local", "admin12345")
TIMEOUT = 15_000


def api_stock(product_id: int) -> int:
    with urllib.request.urlopen(f"{BASE}/api/v1/products/{product_id}") as response:
        return json.load(response)["stock_available"]


@unittest.skipUnless(BASE, "E2E_BASE_URL not set")
class StorefrontE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        cls.pw = sync_playwright().start()
        chrome = os.getenv("E2E_CHROME")
        cls.browser = cls.pw.chromium.launch(
            **({"executable_path": chrome, "args": ["--no-sandbox"]} if chrome else {}))
        cls.shots = os.getenv("E2E_SCREENSHOTS")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.context = self.browser.new_context(viewport={"width": 1280, "height": 900})
        self.page = self.context.new_page()
        self.page.set_default_timeout(TIMEOUT)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.goto(BASE)
        self.page.wait_for_selector("[data-product-id]")

    def tearDown(self):
        if self.shots:
            os.makedirs(self.shots, exist_ok=True)
            self.page.screenshot(path=os.path.join(self.shots, f"{self._testMethodName}.png"),
                                 full_page=True)
        self.context.close()
        self.assertEqual(self.errors, [], "JavaScript errors in the page")

    # -- helpers --------------------------------------------------------------
    def go(self, label):
        self.page.locator("header .main-nav button", has_text=label).first.click()

    def sign_in(self, email, password):
        self.page.click("button[aria-label='Sign in']")
        self.page.fill("input[name=email]", email)
        self.page.fill("input[name=password]", password)
        self.page.click("form button.btn.dark")
        self.page.wait_for_selector(".account-initial")

    def chat(self, message):
        before = self.page.locator(".message-row.agent").count()
        self.page.fill(".chat-composer input", message)
        self.page.click(".chat-composer button")
        self.page.wait_for_function(
            f"document.querySelectorAll('.message-row.agent:not(:has(.typing))').length > {before}")
        return self.page.locator(".message-row.agent").last

    def place_order(self, product_id, quantity=1):
        card = self.page.locator(f"[data-product-id='{product_id}']")
        if not card.is_visible():
            self.page.click("text=See all the good stuff")
        for _ in range(quantity):
            self.page.locator(f"[data-product-id='{product_id}'] .add-btn").click()
            self.page.wait_for_selector(".toast")
        self.page.click(".bag-btn")
        self.page.fill("input[name=name]", "Demo Customer")
        self.page.fill("input[name=phone]", "+20 100 000 0000")
        self.page.fill("input[name=street]", "12 Tahrir Street")
        self.page.fill("input[name=city]", "Cairo")
        self.page.fill("input[name=postal]", "11511")
        self.page.click("text=Place your order")
        self.page.wait_for_selector(".orders-page [data-order-id]")
        return int(self.page.locator(".orders-page [data-order-id]").first.get_attribute("data-order-id"))

    # -- scenario 1 -------------------------------------------------------------
    def test_1_guest_bag_moves_to_account_and_order_reduces_stock(self):
        page = self.page
        stock_before = api_stock(3)
        page.locator("[data-product-id='3'] .add-btn").click()
        page.click(".bag-btn")
        self.assertEqual(page.locator("[data-cart-product]").count(), 1)

        page.click("text=Sign in to order")                 # guest cannot check out
        page.wait_for_selector("input[name=email]")
        page.fill("input[name=email]", CUSTOMER[0])
        page.fill("input[name=password]", CUSTOMER[1])
        page.click("form button.btn.dark")
        page.wait_for_selector("[data-cart-product='3']")    # back in the bag, now on the server

        page.fill("input[name=phone]", "+20 100 000 0000")
        page.fill("input[name=street]", "12 Tahrir Street")
        page.fill("input[name=city]", "Cairo")
        page.fill("input[name=postal]", "11511")
        page.click("text=Place your order")
        page.wait_for_selector(".orders-page [data-order-id]")
        self.assertIn("Order received", page.locator(".order-card").first.inner_text())
        self.assertEqual(api_stock(3), stock_before - 1)
        self.assertEqual(page.locator(".bag-btn b").inner_text(), "0")

    # -- scenario 2 -------------------------------------------------------------
    def test_2_assistant_finds_products_tracks_the_order_and_starts_a_return(self):
        page = self.page
        page.locator("footer button", has_text="Ask your team").click()      # opens the chat
        reply = self.chat("I need a speaker")
        self.assertGreater(reply.locator(".chat-product").count(), 0)          # Sales Agent

        reply = self.chat("where is my order?")
        self.assertIn("sign in", reply.inner_text().lower())                   # guest: no orders

        self.sign_in(*CUSTOMER)
        self.go("Shop")
        order_id = self.place_order(product_id=1)

        page.locator(f"[data-order-id='{order_id}'] button", has_text="Ask about this order").click()
        page.wait_for_selector(".chat-order")
        self.assertIn(f"Order #{order_id}", page.locator(".chat-order").last.inner_text())

        # The store ships and delivers it (admin API), then the customer returns it.
        token = page.evaluate("localStorage.getItem('souq-token')")
        admin_token = self._token(*ADMIN)
        for status in ("confirmed", "processing", "shipped", "delivered"):
            self._api(f"/admin/orders/{order_id}/status", "PATCH", {"status": status}, admin_token)
        reply = self.chat(f"I want to return order {order_id}, it is the wrong colour")
        self.assertIn("Return #", reply.inner_text())
        returns = self._api("/returns", "GET", None, token)
        self.assertEqual([(r["order_id"], r["status"]) for r in returns][:1], [(order_id, "requested")])
        self.go("Orders")
        self.assertIn("Return requested", page.locator(f"[data-order-id='{order_id}']").inner_text())

    # -- scenario 3 -------------------------------------------------------------
    def test_3_agent_drafts_po_admin_approves_and_receives(self):
        page = self.page
        self.sign_in(*ADMIN)                                   # admins land on the dashboard
        page.wait_for_selector(".admin-metrics")
        page.click("text=Run stock check")
        po = page.locator("[data-po-id]", has_text="Wireless Headphones").first
        po.wait_for(timeout=60_000)
        self.assertIn("Awaiting approval", po.inner_text())
        quantity = int(re.search(r"× (\d+)", po.locator(".po-row").first.inner_text()).group(1))
        po_id = po.get_attribute("data-po-id")

        stock_before = api_stock(2)
        card = page.locator(f"[data-po-id='{po_id}']")
        card.locator("text=Looks good, approve").click()
        card.locator("text=Sent to supplier").click()
        card.locator("text=Goods arrived, add to stock").click()
        page.wait_for_selector(f"[data-po-id='{po_id}'] >> text=Stock updated")
        self.assertEqual(api_stock(2), stock_before + quantity)

    # -- API helpers for steps the store team does elsewhere ---------------------
    def _api(self, path, method, body, token):
        request = urllib.request.Request(
            f"{BASE}/api/v1{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    def _token(self, email, password):
        request = urllib.request.Request(
            f"{BASE}/api/v1/auth/login", method="POST",
            data=json.dumps({"email": email, "password": password}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as response:
            return json.load(response)["access_token"]


if __name__ == "__main__":
    unittest.main()
