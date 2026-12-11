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


@lru_cache(maxsize=1)
def sales_agent():
    # Local mode with SALES_MODE=local or when no OpenAI key is set.
    if agent_mode("SALES_MODE") == "local":
        return LocalSales()
    return create_sales_agent()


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
