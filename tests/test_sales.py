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

    def test_budget_without_currency_uses_the_store_currency(self):
        intent = Intent(action="search", query="headphones", category=None, currency=None,
                        min_price=None, max_price=150, requirements=[], preferences=[], reply="")
        self.assertEqual(intent.currency, "USD")

    def test_currency_question_with_a_budget_searches_instead(self):
        self.extractor.invoke.return_value = self.intent.model_copy(update={
            "action": "clarify", "currency": None, "reply": "Which currency?",
        })
        result = self.graph.invoke({"message": "something cheaper for the gym"})
        self.model.bind_tools.assert_called()
        self.assertNotEqual(result["reply"], "Which currency?")

    def test_reply_language_follows_the_latest_message(self):
        from backend.app.agents.sales import reply_language
        self.assertEqual(reply_language("something cheaper for the gym"), "English")
        self.assertEqual(reply_language("عايز حاجة ارخص"), "Egyptian Arabic")
        self.graph.invoke({"message": "Headset for calls"})
        sent = self.extractor.invoke.call_args.args[0][1].content
        self.assertIn('"reply_language": "English"', sent)

    def test_empty_catalog_result_returns_reply(self):
        self.extractor.invoke.return_value = self.intent.model_copy(update={"max_price": 100})
        result = self.graph.invoke({"message": "Headset under EGP 100"})
        self.assertEqual(result["products"], [])
        self.assertEqual(result["reply"], "No suitable products found.")


class CategoryFilterTests(unittest.TestCase):
    """The model may name a category that is not in the catalog ("Headphones")."""

    def setUp(self):
        self.client = QdrantClient(":memory:")
        self.addCleanup(self.client.close)
        self.client.create_collection(
            "products", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE)
        )
        base = {"price": 69, "currency": "USD", "is_active": True, "in_stock": True}
        self.client.upsert("products", [
            models.PointStruct(id=1, vector=[1.0, 0.0], payload={
                **base, "id": 1, "name": "Sport Fit Earbuds", "category": "Audio"}),
            models.PointStruct(id=2, vector=[1.0, 0.0], payload={
                **base, "id": 2, "name": "Trail Bottle", "category": "Outdoors"}),
        ])
        embeddings = Mock()
        embeddings.embed_query.return_value = [1.0, 0.0]
        self.catalog = QdrantCatalog(self.client, embeddings, "products")

    def intent(self, category):
        return Intent(action="search", query="earbuds for the gym", category=category,
                      currency="USD", min_price=None, max_price=100, requirements=[],
                      preferences=[], reply="")

    def test_unknown_category_is_ignored_instead_of_matching_nothing(self):
        ids = {p.id for p in self.catalog.search("earbuds", self.intent("Headphones"))}
        self.assertEqual(ids, {1, 2})
        ids = {p.id for p in self.catalog.search("earbuds", self.intent("سماعات"))}
        self.assertEqual(ids, {1, 2})

    def test_known_category_filters_case_insensitively(self):
        ids = {p.id for p in self.catalog.search("earbuds", self.intent("audio"))}
        self.assertEqual(ids, {1})

    def test_prompt_lists_the_catalog_categories(self):
        from backend.app.agents.sales import EXTRACT
        self.assertIn("Catalog categories: Audio, Home, Outdoors, Tech", EXTRACT)


class FallbackTests(unittest.TestCase):
    def test_a_failing_llm_agent_falls_back_to_keyword_search(self):
        from backend.app.sales_api import _WithLocalFallback
        broken = Mock()
        broken.invoke.side_effect = ValueError("bad structured output")
        result = _WithLocalFallback(broken).invoke({"message": "headphones under $150"})
        self.assertEqual(result["agent"], "sales")
        self.assertTrue(result["products"])
