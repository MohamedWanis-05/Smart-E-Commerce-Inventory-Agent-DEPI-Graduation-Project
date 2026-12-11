"""
factory.py
==========
Builds the Inventory Agent's dependencies.

Model: the shared provider from core/llm.py (LLM_PROVIDER=openai or gemini),
or a dedicated OpenAI-compatible provider for inventory only:
    INVENTORY_MODEL      model name (default: the provider's chat model)
    INVENTORY_API_BASE   base URL (Grok: https://api.x.ai/v1)
    INVENTORY_API_KEY    API key (or XAI_API_KEY / GROK_API_KEY)

Without any API key the runner uses the deterministic rules path
(analyze_stock -> create_alert -> create_po_draft), so reviews still work.
"""
from __future__ import annotations

import logging
import os
from datetime import date

from ...services.inventory_service import InventoryDataPort
from .agent import InventoryRunner
from .inventory_agent_config import AGENT_TIMEOUT_SECONDS

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-4o-mini"

# A dedicated inventory provider (e.g. Grok). Without one, the shared provider
# from core/llm.py (LLM_PROVIDER: OpenAI or Gemini) is used.
_API_KEY_ENVS = ("INVENTORY_API_KEY", "XAI_API_KEY", "GROK_API_KEY")
_API_BASE_ENVS = ("INVENTORY_API_BASE", "XAI_API_BASE")


def _first_env(names: tuple[str, ...]) -> str | None:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return None


def create_chat_model():
    """Create the tool-calling chat model. Raises if it cannot be built."""
    api_base = _first_env(_API_BASE_ENVS)
    api_key = _first_env(_API_KEY_ENVS)
    if api_key is None:
        from ...core import llm
        return llm.chat_model("INVENTORY_MODEL", timeout=AGENT_TIMEOUT_SECONDS, max_retries=6)

    model_name = os.getenv("INVENTORY_MODEL", DEFAULT_MODEL)
    from langchain_openai import ChatOpenAI

    kwargs = {
        "model": model_name,
        "temperature": 0,
        "timeout": AGENT_TIMEOUT_SECONDS,
        "max_retries": 6,
    }
    if api_base:
        kwargs["base_url"] = api_base
    if api_key:
        kwargs["api_key"] = api_key

    return ChatOpenAI(**kwargs)


def create_inventory_port() -> InventoryDataPort:
    """PostgreSQL port. Imported lazily so tests can inject a fake port."""
    from ...db.inventory_port import PostgresInventoryPort

    return PostgresInventoryPort()


def describe_mode() -> str:
    """'llm' when an API key is configured, else 'rules' (for logs)."""
    from ...core.llm import is_configured
    return "llm" if (_first_env(_API_KEY_ENVS) or is_configured()) else "rules"


def create_inventory_runner(port: InventoryDataPort | None = None,
                            today_fn=date.today) -> InventoryRunner:
    """Assemble one runner. A port can be injected for tests / local mode."""
    if port is None:
        port = create_inventory_port()

    model = None
    if describe_mode() == "rules":
        log.warning("no LLM API key set; inventory review uses the "
                    "deterministic rules path")
    else:
        try:
            model = create_chat_model()
            log.info("inventory runner ready (model=%s)", os.getenv(
                "INVENTORY_MODEL", DEFAULT_MODEL))
        except Exception as exc:
            log.warning("inventory LLM unavailable (%s); using the "
                        "deterministic rules path", exc.__class__.__name__)
    return InventoryRunner(port, model, today_fn=today_fn)