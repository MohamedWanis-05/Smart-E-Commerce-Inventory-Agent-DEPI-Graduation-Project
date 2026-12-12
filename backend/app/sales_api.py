import logging
import os
from functools import lru_cache

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated

from .agents.sales import create_sales_agent
from .core.config import agent_mode
from .local_sales import LocalSales

router = APIRouter(tags=["chat"])
ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def sales_mode() -> str:
    """'llm' or 'local', as sales_agent() will choose (also for the startup log)."""
    from .core.llm import embeddings_configured
    if agent_mode("SALES_MODE") == "local" or not embeddings_configured():
        return "local"
    return "llm"


@lru_cache(maxsize=1)
def sales_agent():
    # Local mode with SALES_MODE=local, without an LLM key, or without an
    # embedding provider (the LLM agent searches the catalog in Qdrant).
    if sales_mode() == "local":
        return LocalSales()
    return _WithLocalFallback(create_sales_agent())


class _WithLocalFallback:
    """If the LLM agent fails (provider error, malformed output), answer with
    the keyword search instead of failing the whole chat request."""

    def __init__(self, agent):
        self.agent = agent

    def invoke(self, request):
        try:
            return self.agent.invoke(request)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Sales Agent failed (%s); using keyword search", exc.__class__.__name__)
            return LocalSales().invoke(request)


class ChatRequest(BaseModel):
    message: ChatText
    history: list[ChatText] = Field(default_factory=list, max_length=12)


@router.post("/api/sales/chat")
def chat(request: ChatRequest):
    try:
        return sales_agent().invoke(request.model_dump())
    except Exception:
        logging.getLogger(__name__).exception("Sales request failed")
        raise HTTPException(503, "Sales Agent is temporarily unavailable") from None


# Standalone app (Sales chat only). The full API is backend.app.main:app,
# which also serves this route.
app = FastAPI(title="Sales Agent")
app.include_router(router)
