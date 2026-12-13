"""Staff authentication (SID 8, 11, Phase 4).

httpOnly, SameSite=Lax signed-cookie sessions. No public registration; users
are created by the seed script only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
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

# Login throttling (SID 11). Failures are counted per IP and per email in a
# short rolling window; a successful login clears the counters for that pair.
# In-memory is enough for the single-process MVP but resets on restart.
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_MAX_TRACKED_KEYS = 10_000

_login_failures: dict[str, list[float]] = {}
_login_lock = threading.Lock()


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


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _login_keys(request: Request, email: str) -> tuple[str, str]:
    """One bucket per IP and one per email, so neither alone can be sprayed."""

    return (
        f"ip:{_client_ip(request)}",
        f"email:{email.strip().lower()}",
    )


def _prune_attempts(bucket: list[float], now: float) -> list[float]:
    return [attempt for attempt in bucket if now - attempt < LOGIN_WINDOW_SECONDS]


def _prune_store(now: float) -> None:
    """Drop empty buckets so the map cannot grow without bound."""

    if len(_login_failures) <= _LOGIN_MAX_TRACKED_KEYS:
        return
    stale = [
        key
        for key, bucket in _login_failures.items()
        if not _prune_attempts(bucket, now)
    ]
    for key in stale:
        _login_failures.pop(key, None)
    # Under a sustained attack, shed arbitrary buckets once the map is capped.
    while len(_login_failures) > _LOGIN_MAX_TRACKED_KEYS:
        _login_failures.pop(next(iter(_login_failures)))


def _login_limited(keys: tuple[str, ...]) -> bool:
    now = time.monotonic()
    with _login_lock:
        for key in keys:
            bucket = _prune_attempts(_login_failures.get(key, []), now)
            if bucket:
                _login_failures[key] = bucket
            else:
                _login_failures.pop(key, None)
            if len(bucket) >= LOGIN_MAX_ATTEMPTS:
                return True
    return False


def _record_login_failure(keys: tuple[str, ...]) -> None:
    now = time.monotonic()
    with _login_lock:
        _prune_store(now)
        for key in keys:
            _login_failures.setdefault(key, []).append(now)


def _clear_login_failures(keys: tuple[str, ...]) -> None:
    with _login_lock:
        for key in keys:
            _login_failures.pop(key, None)


def get_db_session():
    with session_scope() as session:
        yield session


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


def _cookie_secure() -> bool:
    """Secure by default outside ``APP_ENV=development`` (plain-http demo)."""

    if settings.session_cookie_secure is not None:
        return settings.session_cookie_secure
    return settings.app_env != "development"


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(),
        max_age=SESSION_MAX_AGE_SECONDS,
        path="/",
    )


@router.post("/login", response_model=UserResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> UserResponse:
    if _secret() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SESSION_SECRET is not configured",
        )
    keys = _login_keys(request, payload.email)
    if _login_limited(keys):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too many login attempts",
            headers={"Retry-After": str(LOGIN_WINDOW_SECONDS)},
        )
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email == payload.email))
        if user is None or not verify_password(payload.password, user.password_hash):
            _record_login_failure(keys)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                                detail="invalid credentials")
        token = _sign({"uid": user.id, "role": user.role,
                       "iat": int(time.time()),
                       "exp": int(time.time()) + SESSION_MAX_AGE_SECONDS})
        if token is None:
            raise HTTPException(status_code=503, detail="SESSION_SECRET is not configured")
        _clear_login_failures(keys)
        _set_cookie(response, token)
        return UserResponse(id=user.id, name=user.name, email=user.email,
                            role=user.role)


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(),
    )
    return {"status": "logged_out"}


@router.get("/me", response_model=UserResponse)
def me(user: Annotated[User, Depends(get_current_user)]) -> UserResponse:
    return UserResponse(id=user.id, name=user.name, email=user.email,
                        role=user.role)


@router.get("/users", response_model=list[UserResponse])
def list_users(
    session: Annotated[Session, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> list[UserResponse]:
    """Staff directory for conversation assignment (session required)."""

    rows = session.scalars(select(User).order_by(User.id)).all()
    return [
        UserResponse(id=row.id, name=row.name, email=row.email, role=row.role)
        for row in rows
    ]


__all__ = ["router", "get_current_user", "require_role"]