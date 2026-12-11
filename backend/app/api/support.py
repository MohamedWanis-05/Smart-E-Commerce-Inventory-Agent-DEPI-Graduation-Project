from __future__ import annotations

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from ..agents.support import create_support_agent
from ..rag.knowledge_base import KnowledgeBase, create_knowledge_base
from .deps import CurrentUser

log = logging.getLogger("api.support")
router = APIRouter(prefix="/support", tags=["chat"])

ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class SupportChatRequest(BaseModel):
    message: ChatText
    history: list[ChatText] = Field(default_factory=list, max_length=12)


class SupportChatResponse(BaseModel):
    agent: str
    reply: str
    orders: list[dict]
    returns: list[dict]
    sources: list[dict]


@lru_cache(maxsize=1)
def knowledge_base() -> KnowledgeBase:
    return create_knowledge_base()


@router.post("/chat", response_model=SupportChatResponse)
def chat(body: SupportChatRequest, user: CurrentUser):
    """Ask the Support Agent about your orders, returns or store policies.
    It only sees the signed-in customer's own orders."""
    try:
        agent = create_support_agent(user.id, knowledge_base())
        return agent.invoke(body.model_dump())
    except Exception:
        log.exception("Support request failed")
        raise HTTPException(503, "Support Agent is temporarily unavailable") from None
