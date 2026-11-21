"""Staff authentication (SID 8, 11, Phase 4).

httpOnly, SameSite=Lax signed-cookie sessions. No public registration; users
are created by the seed script only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.security import verify_password
from database.models import User
from database.session import session_scope

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE_NAME = "session"
# Not specified in the SID; 8h is a sensible default for a demo.
SESSION_MAX_AGE_SECONDS = 8 * 60 * 60


class LoginRequest(BaseModel):
    email: str = Field(min_length=1)
    password: str = Field(min_length=1)


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    role: str


def _secret() -> str | None:
    return settings.session_secret or None


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes | None:
    try:
        pad = "=" * (-len(text) % 4)
        return base64.urlsafe_b64decode(text + pad)
    except (ValueError, base64.binascii.Error):
        return None


def _sign(payload: dict) -> str | None:
    secret = _secret()
    if secret is None:
        return None
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def _unsign(token: str, max_age: int) -> dict | None:
    secret = _secret()
    if secret is None:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    body, sig = parts
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    raw = _b64decode(body)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    exp = data.get("exp")
    if not isinstance(exp, (int, float)) or time.time() > exp:
        return None
    if max_age > 0 and time.time() - float(data.get("iat", 0)) > max_age:
        return None
    return data


def _unauthorized(detail: str = "not authenticated") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def get_current_user(request: Request) -> User:
    if _secret() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SESSION_SECRET is not configured",
        )
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise _unauthorized()
    data = _unsign(token, SESSION_MAX_AGE_SECONDS)
    if data is None:
        raise _unauthorized()
    user_id = data.get("uid")
    if not isinstance(user_id, int):
        raise _unauthorized()
    with session_scope() as session:
        user = session.get(User, user_id)
        if user is None:
            raise _unauthorized()
        return User(id=user.id, name=user.name, email=user.email, role=user.role,
                    password_hash=user.password_hash, created_at=user.created_at)


def require_role(*roles: str):
    def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="insufficient role")
        return user
    return dependency


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=False,  # local demo over http; flip to True in production
        max_age=SESSION_MAX_AGE_SECONDS,
        path="/",
    )


@router.post("/login", response_model=UserResponse)
def login(payload: LoginRequest, response: Response) -> UserResponse:
    if _secret() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SESSION_SECRET is not configured",
        )
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email == payload.email))
        if user is None or not verify_password(payload.password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                                detail="invalid credentials")
        token = _sign({"uid": user.id, "role": user.role,
                       "iat": int(time.time()),
                       "exp": int(time.time()) + SESSION_MAX_AGE_SECONDS})
        if token is None:
            raise HTTPException(status_code=503, detail="SESSION_SECRET is not configured")
        _set_cookie(response, token)
        return UserResponse(id=user.id, name=user.name, email=user.email,
                            role=user.role)


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=UserResponse)
def me(user: Annotated[User, Depends(get_current_user)]) -> UserResponse:
    return UserResponse(id=user.id, name=user.name, email=user.email,
                        role=user.role)


__all__ = ["router", "get_current_user", "require_role"]