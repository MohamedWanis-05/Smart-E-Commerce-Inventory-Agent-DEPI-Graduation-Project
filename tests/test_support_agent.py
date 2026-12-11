"""Support Agent graph and local mode with in-memory data. No network, no database."""
import unittest

from langchain_core.messages import AIMessage, ToolMessage

from backend.app.agents import support
from backend.app.agents.support import LLMSupport, LocalSupport, SupportContext
from backend.app.rag.knowledge_base import LocalKnowledgeBase

KB = LocalKnowledgeBase()


def order(oid, status="shipped", can_return=False):
    return {"id": oid, "status": status, "status_meaning": support._STATUS_HELP[status],
            "total_amount": 79.0, "placed_on": "2026-12-01", "last_update": "2026-12-03",
            "items": [{"name": "Pebble Mini Speaker", "quantity": 1}],
            "can_cancel": False, "can_return": can_return}


class MemoryContext(SupportContext):
    """Same interface as SupportContext, backed by a dict of the user's orders."""

    def __init__(self, orders=()):
        super().__init__(user_id=1, knowledge=KB)
        self.mine = {o["id"]: o for o in orders}
        self.created = []

    def list_my_orders(self, limit=5):
        found = list(self.mine.values())[:limit]
        self.orders.update({o["id"]: o for o in found})
        return {"ok": True, "orders": found}

    def get_order_status(self, order_id):
        if order_id not in self.mine:
            return {"ok": False, "error": f"No order #{order_id} on this account"}
        self.orders[order_id] = self.mine[order_id]
        return {"ok": True, "order": self.mine[order_id]}

    def create_return_request(self, order_id, reason=""):
        o = self.mine.get(order_id)
        if o is None or not o["can_return"]:
            return {"ok": False, "error": "Only delivered orders can be returned"}
        view = {"id": 7, "order_id": order_id, "status": "requested", "reason": reason,
                "requested_on": "2026-12-07"}
        self.created.append(view)
        self.returns[7] = view
        return {"ok": True, "return_request": view}

    def list_my_returns(self):
        return {"ok": True, "returns": self.created}


class FakeModel:
    """Returns scripted AIMessages; records whether tools were bound."""

    def __init__(self, script):
        self.script, self.calls, self.tool_calls_allowed = list(script), [], []

    def bind_tools(self, tools):
        outer = self

        class Bound:
            def invoke(self, messages):
                outer.tool_calls_allowed.append(True)
                return outer._next(messages)
        return Bound()

    def invoke(self, messages):
        self.tool_calls_allowed.append(False)
        return self._next(messages)

    def _next(self, messages):
        self.calls.append(messages)
        return self.script.pop(0)


def call(name, args, cid="c1"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": cid}])


class GraphTests(unittest.TestCase):
    def test_tool_then_answer(self):
        ctx = MemoryContext([order(12)])
        model = FakeModel([call("get_order_status", {"order_id": 12}),
                           AIMessage(content="Order #12 is with the courier.")])
        out = LLMSupport(model, ctx).invoke({"message": "Where is order 12?"})
        self.assertEqual(out["reply"], "Order #12 is with the courier.")
        self.assertEqual([o["id"] for o in out["orders"]], [12])
        tool_msg = model.calls[1][-1]
        self.assertIsInstance(tool_msg, ToolMessage)
        self.assertIn('"status": "shipped"', tool_msg.content)

    def test_other_customers_order_is_not_found(self):
        ctx = MemoryContext([order(12)])
        model = FakeModel([call("get_order_status", {"order_id": 99}),
                           AIMessage(content="I can't find that order.")])
        out = LLMSupport(model, ctx).invoke({"message": "Where is order 99?"})
        self.assertIn("No order #99", model.calls[1][-1].content)
        self.assertEqual(out["orders"], [])

    def test_unknown_tool_and_bad_arguments_do_not_crash(self):
        ctx = MemoryContext([order(12)])
        model = FakeModel([call("delete_everything", {}),
                           call("get_order_status", {"order_id": "abc"}, "c2"),
                           AIMessage(content="Sorry.")])
        out = LLMSupport(model, ctx).invoke({"message": "hi"})
        self.assertEqual(out["reply"], "Sorry.")
        self.assertIn("Unknown tool", model.calls[1][-1].content)
        self.assertIn('"ok": false', model.calls[2][-1].content)

    def test_tool_rounds_are_capped_then_final_answer_without_tools(self):
        ctx = MemoryContext([order(12)])
        loops = [call("list_my_orders", {}, f"c{i}") for i in range(support.MAX_TOOL_ROUNDS)]
        model = FakeModel(loops + [AIMessage(content="Here are your orders.")])
        out = LLMSupport(model, ctx).invoke({"message": "my orders"})
        self.assertEqual(out["reply"], "Here are your orders.")
        self.assertEqual(model.tool_calls_allowed[-1], False)
        self.assertEqual(len(model.calls), support.MAX_TOOL_ROUNDS + 1)

    def test_policy_answer_reports_sources(self):
        ctx = MemoryContext()
        model = FakeModel([call("search_policies", {"query": "shipping cost"}),
                           AIMessage(content="Shipping is free.")])
        out = LLMSupport(model, ctx).invoke({"message": "how much is shipping?"})
        self.assertIn({"document": "Shipping and delivery", "title": "Shipping cost"},
                      out["sources"])


class LocalModeTests(unittest.TestCase):
    def ask(self, text, orders=()):
        ctx = MemoryContext(orders)
        return LocalSupport(ctx).invoke({"message": text}), ctx

    def test_order_status_english_and_arabic(self):
        out, _ = self.ask("Where is order 12?", [order(12)])
        self.assertIn("Order #12", out["reply"])
        self.assertIn("shipped", out["reply"])
        out, _ = self.ask("فين الاوردر رقم 12", [order(12)])
        self.assertIn("مع شركة الشحن", out["reply"])

    def test_unknown_order(self):
        out, _ = self.ask("where is order 55", [order(12)])
        self.assertIn("No order #55", out["reply"])
        out, _ = self.ask("فين طلب 55", [order(12)])
        self.assertIn("مش لاقي طلب رقم 55", out["reply"])

    def test_orders_without_number_lists_recent(self):
        out, _ = self.ask("where is my order?", [order(12), order(13, "delivered")])
        self.assertEqual([o["id"] for o in out["orders"]], [12, 13])

    def test_return_creates_request_or_asks_which_order(self):
        delivered = order(13, "delivered", can_return=True)
        out, ctx = self.ask("I want to return order 13, wrong size", [order(12), delivered])
        self.assertEqual(ctx.created[0]["order_id"], 13)
        self.assertEqual(out["returns"][0]["status"], "requested")
        out, ctx = self.ask("عايز ارجع حاجة", [order(12), delivered])
        self.assertEqual(ctx.created, [])
        self.assertIn("#13", out["reply"])
        self.assertNotIn("#12", out["reply"])
        out, _ = self.ask("return order 12", [order(12)])
        self.assertIn("Only delivered orders", out["reply"])
        out, _ = self.ask("عايز ارجع طلب 12", [order(12)])
        self.assertIn("للطلبات اللي اتسلّمت بس", out["reply"])

    def test_policy_questions(self):
        out, _ = self.ask("what is your return policy?")
        self.assertTrue(out["sources"])
        self.assertIn("30 days", out["reply"])
        out, _ = self.ask("الشحن بكام")
        self.assertIn("free", out["reply"].lower())
        out, _ = self.ask("xylophone quantum banana")
        self.assertIn("support@souq.local", out["reply"])

    def test_product_price_number_is_not_an_order(self):
        out, _ = self.ask("speaker under 150", [order(12)])
        self.assertEqual(out["orders"], [])


if __name__ == "__main__":
    unittest.main()
