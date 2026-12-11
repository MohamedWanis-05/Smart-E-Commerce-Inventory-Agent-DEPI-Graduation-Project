"""
Chat endpoints (Blueprint 7.5): one entry point for the storefront chat.
The Supervisor picks the agent; the conversation is saved per session.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from ..agents.guardrails import mask_card_numbers
from ..agents.supervisor import Supervisor, create_supervisor
from ..services import chat_service
from .deps import CurrentUser, DbSession, OptionalUser

log = logging.getLogger("api.chat")
router = APIRouter(prefix="/chat", tags=["chat"])

ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ChatRequest(BaseModel):
    message: ChatText
    session_id: uuid.UUID | None = None


class ChatResponse(BaseModel):
    session_id: uuid.UUID
    agent: str
    reply: str
    products: list[dict]
    orders: list[dict]
    returns: list[dict]
    sources: list[dict]
    inventory: list[dict]
    guardrail: list[str]


class SessionOut(BaseModel):
    id: uuid.UUID
    title: str | None
    started_at: datetime
    last_message_at: datetime


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    agent_name: str | None
    details: Any
    created_at: datetime


@lru_cache(maxsize=1)
def supervisor() -> Supervisor:
    return create_supervisor()


def _details(result: dict) -> dict:
    """What to keep with the assistant message: ids, not whole payloads."""
    details = {k: [item.get("id") for item in result.get(k, [])]
               for k in ("products", "orders", "returns") if result.get(k)}
    if result.get("sources"):
        details["sources"] = [s["title"] for s in result["sources"]]
    if result.get("guardrail"):
        details["guardrail"] = result["guardrail"]
    return details


@router.post("", response_model=ChatResponse)
def chat(body: ChatRequest, db: DbSession, user: OptionalUser):
    """Send a message. Leave session_id empty to start a conversation, then send
    the returned session_id with the next messages. Sign in for order and return
    questions; product questions work without signing in."""
    chat_session = (chat_service.get_session(db, body.session_id, user) if body.session_id
                    else chat_service.start_session(db, user, body.message))
    history = chat_service.history_for_agents(db, chat_session)
    db.commit()   # do not hold a transaction open while the agents think

    try:
        result = supervisor().invoke({
            "message": body.message, "history": history,
            "user": {"id": user.id, "role": user.role} if user else None,
        })
    except Exception:
        log.exception("Chat request failed")
        raise HTTPException(503, "The assistant is temporarily unavailable") from None

    # Never store card numbers in the history.
    stored_message, _ = mask_card_numbers(body.message)
    chat_service.save_turn(db, chat_session, stored_message, result["reply"],
                           result["agent"], _details(result))
    db.commit()
    return {"session_id": chat_session.id,
            **{k: result.get(k, []) for k in ("products", "orders", "returns", "sources",
                                              "inventory", "guardrail")},
            "agent": result["agent"], "reply": result["reply"]}


@router.get("/sessions", response_model=list[SessionOut])
def my_sessions(db: DbSession, user: CurrentUser):
    return chat_service.list_sessions(db, user)


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
def session_messages(session_id: uuid.UUID, db: DbSession, user: OptionalUser):
    chat_session = chat_service.get_session(db, session_id, user)
    return [{"id": m.id, "role": m.role, "content": m.content, "agent_name": m.agent_name,
             "details": m.tool_calls, "created_at": m.created_at}
            for m in chat_service.list_messages(db, chat_session)]
