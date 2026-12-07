from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from ..core.security import create_access_token
from ..schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserOut
from ..services import auth_service
from .deps import CurrentUser, DbSession

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(user) -> TokenResponse:
    token, expires_in = create_access_token(user.id, user.role)
    return TokenResponse(access_token=token, expires_in=expires_in,
                         user=UserOut.model_validate(user))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: DbSession):
    """Create a customer account and return a token (no separate login needed)."""
    user = auth_service.register_customer(db, body.email, body.password, body.full_name)
    db.commit()
    return _token_response(user)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: DbSession):
    user = auth_service.authenticate(db, body.email, body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    return _token_response(user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user
