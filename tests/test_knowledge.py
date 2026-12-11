"""Knowledge base (RAG over store policies). No network, no database."""
import unittest
from unittest.mock import Mock

from qdrant_client import QdrantClient

from backend.app.rag.knowledge_base import (LocalKnowledgeBase, QdrantKnowledgeBase,
                                            load_chunks, normalize, seed)


class ChunkTests(unittest.TestCase):
    def test_every_section_becomes_a_chunk_with_stable_ids(self):
        chunks = load_chunks()
        self.assertGreaterEqual(len(chunks), 20)
        self.assertEqual(len({c.id for c in chunks}), len(chunks))
        self.assertEqual([c.id for c in chunks], [c.id for c in load_chunks()])
        self.assertTrue(all(c.text and "<!--" not in c.text for c in chunks))
        self.assertEqual({c.source for c in chunks},
                         {"orders_payment", "returns", "shipping", "warranty_account"})

    def test_arabic_normalization(self):
        self.assertEqual(normalize("الإرجاع إيه؟ مُرتجع"), normalize("الارجاع ايه؟ مرتجع"))


class LocalSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = LocalKnowledgeBase()

    def top(self, query):
        results = self.kb.search(query, k=1)
        return results[0]["title"] if results else None

    def test_english_questions(self):
        self.assertEqual(self.top("how long does delivery take"), "Delivery time")
        self.assertEqual(self.top("can I pay cash on delivery"), "Payment methods")
        self.assertEqual(self.top("when do I get my refund"), "Refunds")
        self.assertEqual(self.top("how do I cancel my order"), "Cancelling an order")

    def test_egyptian_arabic_questions(self):
        self.assertEqual(self.top("الشحن بياخد كام يوم"), "Delivery time")
        self.assertEqual(self.top("الشحن بكام"), "Shipping cost")
        self.assertEqual(self.top("ازاي ارجع المنتج"), "How to start a return")
        self.assertEqual(self.top("ضمان السماعة كام"), "Warranty")
        self.assertEqual(self.top("فين الاوردر بتاعي"), "Tracking an order")

    def test_unrelated_question_finds_nothing(self):
        self.assertEqual(self.kb.search("xylophone quantum banana"), [])


class QdrantSearchTests(unittest.TestCase):
    def test_seed_and_search_with_score_threshold(self):
        chunks = load_chunks()[:3]
        client = QdrantClient(":memory:")
        self.addCleanup(client.close)
        embeddings = Mock()
        embeddings.embed_documents.return_value = [[1.0, 0.0], [0.0, 1.0], [0.7, 0.7]]
        self.assertEqual(seed(client, embeddings, "kb", chunks), 3)
        self.assertEqual(seed(client, embeddings, "kb", chunks), 3)   # rebuild, no duplicates

        embeddings.embed_query.return_value = [1.0, 0.0]
        results = QdrantKnowledgeBase(client, embeddings, "kb", min_score=0.5).search("q", k=3)
        self.assertEqual([r["title"] for r in results], [chunks[0].title, chunks[2].title])
        self.assertEqual(results[0]["id"], chunks[0].id)


if __name__ == "__main__":
    unittest.main()
