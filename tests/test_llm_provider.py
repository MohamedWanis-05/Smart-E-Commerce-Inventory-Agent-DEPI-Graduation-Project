"""LLM provider selection (OpenAI / Gemini). Builds clients, makes no network calls."""
import os
import unittest
from unittest.mock import patch

from backend.app.core import config, llm

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def env(**values):
    return patch.dict(os.environ, values, clear=True)


class ProviderTests(unittest.TestCase):
    def test_openai_is_the_default(self):
        with env(OPENAI_API_KEY="sk-test"):
            model = llm.chat_model("SALES_MODEL")
            self.assertEqual(model.model_name, "gpt-4o-mini")
            self.assertIsNone(model.openai_api_base)
            self.assertTrue(llm.is_openai())
            emb = llm.embeddings()
            self.assertEqual(emb.model, "text-embedding-3-small")
            self.assertTrue(emb.check_embedding_ctx_length)

    def test_gemini_preset(self):
        with env(LLM_PROVIDER="gemini", GEMINI_API_KEY="g-test"):
            self.assertTrue(llm.is_configured())
            model = llm.chat_model("SUPPORT_MODEL", timeout=30)
            self.assertEqual(model.model_name, "gemini-2.5-flash")
            self.assertEqual(model.openai_api_base, GEMINI_URL)
            self.assertEqual(model.openai_api_key.get_secret_value(), "g-test")
            emb = llm.embeddings()
            self.assertEqual(emb.model, "gemini-embedding-001")
            self.assertEqual(emb.openai_api_base, GEMINI_URL)
            self.assertFalse(emb.check_embedding_ctx_length)   # send text, not token ids
            self.assertFalse(llm.is_openai())

    def test_model_overrides(self):
        with env(LLM_PROVIDER="gemini", GEMINI_API_KEY="g", LLM_MODEL="gemini-2.5-flash-lite",
                 SALES_MODEL="gemini-3.5-flash", EMBEDDING_MODEL="gemini-embedding-2"):
            self.assertEqual(llm.chat_model_name("SALES_MODEL"), "gemini-3.5-flash")
            self.assertEqual(llm.chat_model_name("SUPPORT_MODEL"), "gemini-2.5-flash-lite")
            self.assertEqual(llm.embedding_model_name(), "gemini-embedding-2")

    def test_openai_key_alone_does_not_enable_gemini(self):
        with env(LLM_PROVIDER="gemini", OPENAI_API_KEY="sk-test"):
            self.assertFalse(llm.is_configured())
            self.assertEqual(config.agent_mode("SALES_MODE"), "local")
        with env(LLM_PROVIDER="gemini", GEMINI_API_KEY="g"):
            self.assertEqual(config.agent_mode("SALES_MODE"), "llm")

    def test_unknown_provider(self):
        with env(LLM_PROVIDER="banana", OPENAI_API_KEY="sk"):
            self.assertFalse(llm.is_configured())
            self.assertIn("invalid", llm.describe())
            with self.assertRaises(ValueError):
                llm.chat_model()

    def test_describe_never_shows_the_key(self):
        with env(LLM_PROVIDER="gemini", GEMINI_API_KEY="g-secret-value"):
            text = llm.describe()
            self.assertIn("gemini", text)
            self.assertIn("key=set", text)
            self.assertNotIn("g-secret-value", text)


class FakeModel:
    def __init__(self):
        self.calls = []

    def with_structured_output(self, schema, **kwargs):
        self.calls.append(kwargs)
        return self


class StructuredOutputTests(unittest.TestCase):
    def test_function_calling_outside_openai(self):
        with env(OPENAI_API_KEY="sk"):
            model = FakeModel()
            llm.structured(model, dict)
            self.assertEqual(model.calls, [{}])
        with env(LLM_PROVIDER="gemini", GEMINI_API_KEY="g"):
            model = FakeModel()
            llm.structured(model, dict)
            self.assertEqual(model.calls, [{"method": "function_calling"}])


class AgentFactoryTests(unittest.TestCase):
    def test_every_agent_builds_with_gemini(self):
        from backend.app.agents.inventory.factory import create_chat_model, describe_mode
        from backend.app.agents.support import LLMSupport, create_support_agent
        from backend.app.rag.knowledge_base import LocalKnowledgeBase, describe_mode as kb_mode

        with env(LLM_PROVIDER="gemini", GEMINI_API_KEY="g", SALES_QDRANT_PATH=":memory:"):
            self.assertIsInstance(create_support_agent(1, LocalKnowledgeBase()), LLMSupport)
            self.assertEqual(create_chat_model().openai_api_base, GEMINI_URL)
            self.assertEqual((describe_mode(), kb_mode()), ("llm", "qdrant"))

            from backend.app.agents.sales import create_sales_agent
            from backend.app.agents.supervisor import LLMRouter, create_supervisor
            create_sales_agent()
            supervisor = create_supervisor()
            self.assertIn("route", supervisor.graph.get_graph().nodes)


if __name__ == "__main__":
    unittest.main()
