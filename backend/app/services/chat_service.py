"""
chat_service.py
===============
Chat sessions and message history (Blueprint FR-7).

Access rules
    * A session started by a signed-in user belongs to that user only.
    * A session started without signing in can be continued by anyone who has
      its id (a random UUID); signing in later does not expose the user's
      other sessions.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ChatMessage, ChatSession, User
from .errors import NotFound

HISTORY_MESSAGES = 8
TITLE_CHARS = 60


def get_session(db: Session, session_id: uuid.UUID, user: User | None) -> ChatSession:
    chat = db.get(ChatSession, session_id)
    if chat is None or (chat.user_id is not None and (user is None or chat.user_id != user.id)):
        raise NotFound("Chat session not found")
    return chat


def start_session(db: Session, user: User | None, first_message: str) -> ChatSession:
    title = first_message.strip().replace("\n", " ")
    if len(title) > TITLE_CHARS:
        title = title[:TITLE_CHARS - 3].rstrip() + "..."
    chat = ChatSession(id=uuid.uuid4(), user_id=user.id if user else None, title=title)
    db.add(chat)
    db.flush()
    return chat


def history_for_agents(db: Session, chat: ChatSession, limit: int = HISTORY_MESSAGES) -> list[str]:
    """The last messages as plain lines, oldest first, for the agents' context."""
    rows = list(db.scalars(select(ChatMessage).where(ChatMessage.session_id == chat.id)
                           .order_by(ChatMessage.id.desc()).limit(limit)))
    return [("Customer: " if m.role == "user" else "Assistant: ") + m.content
            for m in reversed(rows)]


def save_turn(db: Session, chat: ChatSession, user_text: str, reply: str, agent: str,
              details: dict) -> None:
    db.add(ChatMessage(session_id=chat.id, role="user", content=user_text))
    db.add(ChatMessage(session_id=chat.id, role="assistant", content=reply, agent_name=agent,
                       tool_calls=details or None))
    chat.last_message_at = datetime.now(timezone.utc)
    db.flush()


def list_sessions(db: Session, user: User) -> list[ChatSession]:
    return list(db.scalars(select(ChatSession).where(ChatSession.user_id == user.id)
                           .order_by(ChatSession.last_message_at.desc())))


def list_messages(db: Session, chat: ChatSession) -> list[ChatMessage]:
    return list(db.scalars(select(ChatMessage).where(ChatMessage.session_id == chat.id)
                           .order_by(ChatMessage.id)))
