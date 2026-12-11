"""Settings and .env loading."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.core import config


class DotenvTests(unittest.TestCase):
    def load(self, text, environ):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text(text, encoding="utf-8")
            with patch.object(config, "ROOT_DIR", Path(tmp)), \
                    patch.dict(os.environ, environ, clear=True):
                config._load_dotenv()
                return dict(os.environ)

    def test_env_file_fills_missing_and_empty_variables(self):
        env = self.load('A=from-file\nB="quoted"\n# comment\nC=file\nD=x=y\n',
                        {"B": "", "C": "from-env"})
        self.assertEqual(env["A"], "from-file")
        self.assertEqual(env["B"], "quoted")      # empty env var no longer hides .env
        self.assertEqual(env["C"], "from-env")    # a real value still wins
        self.assertEqual(env["D"], "x=y")

    def test_agent_mode(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-x"}, clear=True):
            self.assertEqual(config.agent_mode("SALES_MODE"), "llm")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-x", "SALES_MODE": "local"},
                        clear=True):
            self.assertEqual(config.agent_mode("SALES_MODE"), "local")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "  "}, clear=True):
            self.assertEqual(config.agent_mode("SALES_MODE"), "local")


if __name__ == "__main__":
    unittest.main()
