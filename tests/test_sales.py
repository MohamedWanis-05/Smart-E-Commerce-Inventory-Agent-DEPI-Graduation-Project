import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from qdrant_client import QdrantClient, models

from backend.app.agents.sales import (
    Intent, Pick, QdrantCatalog, Recommendation, Reply, build_sales_agent,
)


class SalesTests(unittest.TestCase):
    def setUp(self):
        client = QdrantClient(":memory:")
        self.addCleanup(client.close)
        client.create_collection(
            "products", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE)
        )
        payload = {
            "name": "Headset", "price": 1000, "currency": "EGP",
            "is_active": True, "in_stock": True,
        }
        variants = ({}, {"price": 2000}, {"in_stock": False}, {"currency": "USD"})
        client.upsert("products", [
            models.PointStruct(id=index, vector=[1.0, 0.0], payload={**payload, **variant, "id": index})
            for index, variant in enumerate(variants, start=1)
        ])
        embeddings = Mock()
        embeddings.embed_query.return_value = [1.0, 0.0]
        self.intent = Intent(
            action="search", query="headset for calls", category=None, currency="EGP",
            min_price=None, max_price=1500, requirements=[], preferences=["calls"], reply="",
        )
        self.model = Mock()
        self.extractor = Mock()
        self.extractor.invoke.return_value = self.intent
        recommender = Mock()
        recommender.invoke.return_value = Recommendation(picks=[
            Pick(id=2, reason="Over budget"), Pick(id=1, reason="Fits the budget"),
        ])
        no_match = Mock()
        no_match.invoke.return_value = Reply(reply="No suitable products found.")
        self.model.with_structured_output.side_effect = {
            Intent: self.extractor, Recommendation: recommender, Reply: no_match,
        }.__getitem__
        self.model.bind_tools.return_value.invoke.return_value = SimpleNamespace(tool_calls=[
            {"name": "search_products", "args": {"query": "untrusted rewrite"}},
        ])
        self.graph = build_sales_agent(self.model, QdrantCatalog(client, embeddings, "products"))
        self.embeddings = embeddings

    def test_tool_filters_catalog_and_rejects_unretrieved_ids(self):
        result = self.graph.invoke({"message": "Headset for calls under EGP 1500"})
        self.assertEqual([item["id"] for item in result["products"]], [1])
        self.embeddings.embed_query.assert_called_once_with(self.intent.query)

    def test_clarification_skips_tool_call(self):
        self.extractor.invoke.return_value = self.intent.model_copy(update={
            "action": "clarify", "reply": "What type of product are you looking for?",
        })
        result = self.graph.invoke({"message": "Find me something"})
        self.assertEqual(result["products"], [])
        self.assertEqual(result["reply"], self.extractor.invoke.return_value.reply)
        self.model.bind_tools.assert_not_called()

    def test_empty_catalog_result_returns_reply(self):
        self.extractor.invoke.return_value = self.intent.model_copy(update={"max_price": 100})
        result = self.graph.invoke({"message": "Headset under EGP 100"})
        self.assertEqual(result["products"], [])
        self.assertEqual(result["reply"], "No suitable products found.")
