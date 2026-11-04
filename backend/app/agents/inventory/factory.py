"""
factory.py (Inventory Agent)
============================
WHAT THIS FILE DOES
    Builds a ready-to-run InventoryAgent, the same way create_sales_agent() builds
    the Sales Agent: it reads environment variables and wires the LLM.

ENVIRONMENT VARIABLES
    INVENTORY_MODEL   OpenAI chat model name (optional, default gpt-4o-mini)
    OPENAI_API_KEY    already used by the Sales Agent; if missing we use templates

PIPELINE
    create_inventory_agent(port)
        -> InventoryTools(port)            tools bound to the data store
        -> llm_call (optional)             wraps ChatOpenAI.invoke(system, user)
        -> InventoryAgent(tools, llm_call)

    If the LLM cannot be created (no API key, package missing) we log a warning
    and continue with templates: the reason text is nice-to-have, never required.
"""
from __future__ import annotations

import logging
import os
from datetime import date

from ...services.inventory_service import InventoryDataPort
from .agent import InventoryAgent, LLMCall
from .tools import InventoryTools

log = logging.getLogger(__name__)


def _create_llm_call() -> LLMCall | None:
    """Return a (system, user) -> text function backed by ChatOpenAI, or None."""
    try:
        # Imported here so tests and local mode do not need langchain installed.
        from langchain_core.messages import HumanMessage, SystemMessage
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(model=os.getenv("INVENTORY_MODEL", "gpt-4o-mini"),
                           temperature=0, timeout=15, max_retries=1)  # Blueprint 6.7
    except Exception:
        log.warning("Inventory LLM unavailable; using template reasons", exc_info=True)
        return None

    def llm_call(system: str, user: str) -> str:
        reply = model.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        return str(reply.content)

    return llm_call


def create_inventory_agent(port: InventoryDataPort, today_fn=date.today) -> InventoryAgent:
    """Assemble tools + optional LLM into an agent."""
    return InventoryAgent(InventoryTools(port, today_fn=today_fn), _create_llm_call())
