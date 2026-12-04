"""
Graph tests with a scripted fake model. No network, no database.

Run:
    python -m unittest discover -s tests -p "test_inventory_graph.py" -t . -v
"""
from __future__ import annotations

import asyncio
import statistics
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError

from backend.app.agents.inventory import agent as agent_mod
from backend.app.agents.inventory import graph as graph_mod
from backend.app.agents.inventory.agent import InventoryRunner, ReviewReport
from backend.app.agents.inventory.graph import build_review_graph
from backend.app.services.inventory_service import ProductStockData


PRODUCT = ProductStockData(
    product_id=1, sku="P-1", name="One",
    quantity_on_hand=10, quantity_reserved=0,
    daily_sales=[1] * 20, supplier_id=1, lead_time_days=5,
)

PRODUCT_2 = ProductStockData(
    product_id=2, sku="P-2", name="Two",
    quantity_on_hand=50, quantity_reserved=0,
    daily_sales=[1] * 20, supplier_id=1, lead_time_days=5,
)


def tool_call(name="analyze_stock", product_id=1, call_id="c1"):
    return AIMessage(content="", tool_calls=[{
        "name": name,
        "args": {"product_id": product_id},
        "id": call_id,
    }])


def initial_state():
    return {
        "messages": [],
        "rounds": 0,
        "reviewed": False,
        "data_issues": [],
        "summary": "",
        "exhausted": False,
    }


class FakeModel:
    """Each ainvoke returns the next scripted item."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages, config=None):
        self.calls += 1
        if not self.script:
            raise AssertionError(f"unexpected model call #{self.calls}")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item(messages)
        return item


class FakeTool:
    def __init__(self, name, result):
        self.name = name
        self._result = result
        self.calls = 0

    async def ainvoke(self, args):
        self.calls += 1
        if isinstance(self._result, BaseException):
            raise self._result
        return self._result


class FakePort:
    def __init__(self, products):
        self.products = list(products)

    def get_inventory_snapshot(self):
        return self.products


class GraphTests(unittest.IsolatedAsyncioTestCase):

    async def test_budget_routing_stops_at_max(self):
        model = FakeModel([tool_call(call_id="c1"), tool_call(call_id="c2")])
        final = FakeModel([AIMessage(content="done")])
        graph = build_review_graph(
            report=ReviewReport(),
            product=PRODUCT,
            tools_by_name={"analyze_stock": FakeTool("analyze_stock", {"ok": True})},
            model=model,
            final_model=final,
            max_steps=2,
        )
        state = await graph.ainvoke(initial_state(), config={"recursion_limit": 50})

        self.assertEqual(model.calls, 2)          # no extra agent call
        self.assertEqual(final.calls, 1)
        self.assertEqual(state["rounds"], 2)
        self.assertTrue(state["exhausted"])
        self.assertTrue(state["reviewed"])

    async def test_no_tool_calls_ends_immediately(self):
        model = FakeModel([AIMessage(content="all good")])
        final = FakeModel([])
        graph = build_review_graph(
            report=ReviewReport(), product=PRODUCT, tools_by_name={},
            model=model, final_model=final,
        )
        state = await graph.ainvoke(initial_state(), config={"recursion_limit": 20})

        self.assertEqual(final.calls, 0)
        self.assertEqual(state["summary"], "all good")
        self.assertFalse(state["reviewed"])

    async def test_tool_failure_is_observation(self):
        model = FakeModel([tool_call("boom"), AIMessage(content="done")])
        report = ReviewReport()
        graph = build_review_graph(
            report=report, product=PRODUCT,
            tools_by_name={"boom": FakeTool("boom", RuntimeError("x"))},
            model=model, final_model=FakeModel([]),
        )
        state = await graph.ainvoke(initial_state(), config={"recursion_limit": 20})

        self.assertFalse(state["reviewed"])
        calls = [e for e in report.trace if e["step"] == "TOOL_CALL"]
        self.assertFalse(calls[0]["ok"])
        self.assertEqual(calls[0]["error_code"], "TOOL_FAILED")

    async def test_final_model_failure_is_execution_error(self):
        model = FakeModel([tool_call(), RuntimeError("summary down")])
        runner = InventoryRunner(FakePort([PRODUCT]), model)

        with mock.patch.object(agent_mod.cfg, "MAX_AGENT_STEPS", 1):
            report = await runner.arun()

        self.assertEqual(report.status, "failed")
        self.assertEqual(report.products_checked, 0)
        self.assertEqual(report.failed[0]["error_code"], "RuntimeError")

    async def test_per_product_timeout_continues(self):
        async def hang(messages):
            await asyncio.sleep(10)

        model = FakeModel([
            hang,
            tool_call(product_id=2, call_id="c1"),
            AIMessage(content="done"),
        ])
        runner = InventoryRunner(FakePort([PRODUCT, PRODUCT_2]), model)

        with mock.patch.object(agent_mod.cfg, "AGENT_TIMEOUT_SECONDS", 0.05):
            report = await runner.arun()

        self.assertEqual(report.products_attempted, 2)
        self.assertEqual(report.products_checked, 1)
        statuses = {r["product_id"]: r["status"] for r in report.results}
        self.assertEqual(statuses[1], "timeout")
        self.assertEqual(statuses[2], "completed")
        self.assertEqual(report.status, "partial")

    async def test_next_product_after_model_error(self):
        model = FakeModel([
            RuntimeError("provider down"),
            tool_call(product_id=2, call_id="c1"),
            AIMessage(content="done"),
        ])
        report = await InventoryRunner(
            FakePort([PRODUCT, PRODUCT_2]), model
        ).arun()

        self.assertEqual(report.products_attempted, 2)
        self.assertEqual(report.products_checked, 1)
        self.assertEqual(report.status, "partial")

    async def test_duplicate_data_issues_deduped(self):
        issue = {
            "ok": True, "product_id": 1, "is_clean": False,
            "issues": ["missing_sales_history"],
        }
        model = FakeModel([
            tool_call("check_inventory_data", call_id="c1"),
            tool_call("check_inventory_data", call_id="c2"),
            AIMessage(content="done"),
        ])
        runner = InventoryRunner(FakePort([PRODUCT]), FakeModel([]))

        _, status, error, issues = await runner._review_product(
            model,
            FakeModel([]),
            {"check_inventory_data": FakeTool("check_inventory_data", issue)},
            PRODUCT,
            ReviewReport(),
        )

        self.assertEqual(issues, ["missing_sales_history"])
        self.assertEqual(status, "incomplete")
        self.assertEqual(error, "DATA_ISSUE")

    async def test_graph_recursion_error_not_no_evidence(self):
        class BoomGraph:
            async def ainvoke(self, *args, **kwargs):
                raise GraphRecursionError("too many supersteps")

        runner = InventoryRunner(FakePort([PRODUCT]), FakeModel([]))

        with mock.patch.object(
            graph_mod, "build_review_graph", return_value=BoomGraph()
        ):
            report = await runner.arun()

        self.assertEqual(report.status, "failed")
        self.assertEqual(report.failed[0]["error_code"], "GraphRecursionError")
        self.assertNotIn("NO_EVIDENCE", " ".join(report.unresolved))

    async def test_graph_construction_benchmark(self):
        times = []
        for _ in range(50):
            start = time.perf_counter()
            build_review_graph(
                report=ReviewReport(), product=PRODUCT, tools_by_name={},
                model=FakeModel([]), final_model=FakeModel([]),
            )
            times.append(time.perf_counter() - start)

        median_ms = statistics.median(times) * 1000
        print(f"\ngraph build median: {median_ms:.2f} ms")
        self.assertLess(median_ms, 50.0)


if __name__ == "__main__":
    unittest.main()