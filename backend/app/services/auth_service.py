from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.security import hash_password, verify_password
from ..models import User
from .errors import Conflict


def register_customer(db: Session, email: str, password: str, full_name: str) -> User:
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise Conflict("An account with this email already exists")
    user = User(email=email, password_hash=hash_password(password),
                full_name=full_name, role="customer")
    db.add(user)
    db.flush()
    return user


def authenticate(db: Session, email: str, password: str) -> User | None:
    """Return the user for valid credentials, else None (same answer for
    unknown email and wrong password, so emails cannot be probed)."""
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        return None
    return user
