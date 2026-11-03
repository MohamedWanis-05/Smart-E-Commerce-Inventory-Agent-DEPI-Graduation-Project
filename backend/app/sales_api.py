import logging
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated

from .agents.sales import create_sales_agent

app = FastAPI()
ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
sales_agent = lru_cache(maxsize=1)(create_sales_agent)


class ChatRequest(BaseModel):
    message: ChatText
    history: list[ChatText] = Field(default_factory=list, max_length=12)


@app.post("/api/sales/chat")
def chat(request: ChatRequest):
    try:
        return sales_agent().invoke(request.model_dump())
    except Exception:
        logging.getLogger(__name__).exception("Sales request failed")
        raise HTTPException(503, "Sales Agent is temporarily unavailable") from None
