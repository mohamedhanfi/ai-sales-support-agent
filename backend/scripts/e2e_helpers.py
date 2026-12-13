"""Helpers for the end-to-end chat harness (Phase 5/6 test stand-in).

The customer turn simulated here is exactly what a future inbound channel
adapter must do (SID 7.1/7.2): save the customer message and insert its
``AiJob`` in the same transaction, then let the worker process it. No real
inbound adapter exists yet, so this is a stand-in, not product code.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from ai.contract import FunnelState, GenerateReplyResult
from ai.output_guard import extract_prices
from backend.conversations.jobs import recover_stuck_jobs, take_next_job
from backend.conversations.worker import process_batch
from backend.core.security import hash_password
from database.models import (
    AiJob,
    AiRun,
    Conversation,
    Customer,
    HandoffEvent,
    Message,
    Product,
    ProductVariant,
    User,
)
from database.models.base import Base

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKING_DB = REPO_ROOT / "database" / "storage" / "app.db"
TRANSCRIPT_DIR = REPO_ROOT / "Data" / "work" / "e2e" / "transcripts"


# ---------------------------------------------------------------------------
# Database preparation (never touches the working database)
# ---------------------------------------------------------------------------


def prepare_temp_db() -> tuple[Path, Path]:
    """Copy the working DB to a temp dir, migrate it, and seed an owner.

    Returns ``(temp_dir, db_path)``. The working database is only read.
    """

    temp_dir = Path(tempfile.mkdtemp(prefix="e2e-"))
    db_path = temp_dir / "e2e.db"
    if WORKING_DB.exists():
        shutil.copyfile(WORKING_DB, db_path)
    else:
        db_path.touch()
    database_url = f"sqlite:///{db_path.as_posix()}"
    env = {**os.environ, "DATABASE_URL": database_url, "PYTHONPATH": str(REPO_ROOT)}
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "database/alembic.ini", "upgrade", "head"],
        cwd=REPO_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    engine = create_engine(database_url)
    try:
        ensure_owner(engine)
    finally:
        engine.dispose()
    return temp_dir, db_path


def ensure_owner(engine) -> User:
    """Create the configured owner in the given (temporary) database."""

    from backend.core.config import settings as backend_settings

    email = (backend_settings.seed_owner_email or "").strip()
    password = backend_settings.seed_owner_password or ""
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        user = session.scalar(select(User).where(User.email == email)) if email else None
        if user is None and email and password:
            user = User(
                name=(backend_settings.seed_owner_name or "Owner").strip() or "Owner",
                email=email,
                password_hash=hash_password(password),
                role="owner",
            )
            session.add(user)
            session.commit()
            session.refresh(user)
        return user


def make_factory(db_path: Path):
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def create_all_factory() -> tuple[Any, Any]:
    """In-memory factory for deterministic pytest scenarios."""

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


# ---------------------------------------------------------------------------
# Conversation simulation (stand-in for a future inbound adapter)
# ---------------------------------------------------------------------------


def create_conversation(
    factory,
    *,
    display_name: str = "E2E Customer",
    channel: str = "website",
    token: str | None = None,
) -> tuple[int, str]:
    import secrets as _secrets

    token = token or _secrets.token_urlsafe(32)
    with factory() as session:
        customer = Customer(display_name=display_name)
        session.add(customer)
        session.flush()
        conversation = Conversation(
            customer_id=customer.id,
            channel=channel,
            public_token=token,
            status="AI_HANDLING",
        )
        session.add(conversation)
        session.commit()
        return conversation.id, token


def enqueue_customer_turn(factory, conversation_id: int, text: str) -> int:
    """Save a customer message and its job in one transaction."""

    with factory() as session:
        message = Message(
            conversation_id=conversation_id,
            sender_type="customer",
            message_type="text",
            content=text,
            message_status="received",
        )
        session.add(message)
        session.flush()
        session.add(AiJob(message_id=message.id, conversation_id=conversation_id))
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            from database.models.base import utcnow

            conversation.last_customer_message_at = utcnow()
            conversation.updated_at = utcnow()
        session.commit()
        return message.id


GenerateFn = Callable[..., GenerateReplyResult]


def process_until_idle(
    factory,
    generate: GenerateFn | None = None,
    *,
    settings=None,
    max_batches: int = 20,
) -> list[dict[str, Any]]:
    """Run worker batches until the queue is empty (or max_batches)."""

    outcomes: list[dict[str, Any]] = []
    with factory() as session:
        for _ in range(max_batches):
            batch = take_next_job(session)
            if batch is None:
                break
            try:
                if generate is None:
                    outcome = process_batch(session, batch, settings=settings)  # type: ignore[arg-type]
                else:
                    outcome = process_batch(session, batch, generate=generate, settings=settings)  # type: ignore[arg-type]
                outcomes.append(
                    {
                        "conversation_id": outcome.conversation_id,
                        "status": outcome.status,
                        "reply_saved": outcome.reply_saved,
                        "handoff_reason": outcome.handoff_reason,
                    }
                )
            except Exception as error:  # noqa: BLE001 - record, do not hide
                session.rollback()
                outcomes.append(
                    {
                        "conversation_id": batch.conversation_id,
                        "status": "exception",
                        "reply_saved": False,
                        "handoff_reason": None,
                        "exception": f"{type(error).__name__}: {error}",
                    }
                )
                # Mark failed like the worker does, then stop this drain.
                from backend.conversations.worker import fail_batch

                try:
                    # Re-take not possible after rollback; jobs were rolled back
                    # to pending. Mark them failed via a fresh batch lookup.
                    pending = session.execute(
                        select(AiJob).where(
                            AiJob.conversation_id == batch.conversation_id,
                            AiJob.status == "pending",
                        )
                    ).scalars().all()
                    if pending:
                        from backend.conversations.jobs import JobBatch

                        fail_batch(
                            session,
                            JobBatch(batch.conversation_id, [j.message_id for j in pending], pending),
                            error=f"{type(error).__name__}: {error}",
                        )
                except Exception:  # noqa: BLE001
                    session.rollback()
                break
    return outcomes


def recover_jobs(factory, *, max_attempts: int = 3) -> int:
    with factory() as session:
        return recover_stuck_jobs(session, max_attempts=max_attempts)


# ---------------------------------------------------------------------------
# Fake model
# ---------------------------------------------------------------------------


@dataclass
class FakeGenerate:
    """Scripted ``generate`` replacement for deterministic scenarios."""

    replies: list[tuple[str, str]] = field(default_factory=list)  # (kind, value)
    flip_to_human: bool = False

    def __call__(self, request, session=None, settings=None) -> GenerateReplyResult:
        if self.flip_to_human and session is not None and request.conversation_id:
            conversation = session.get(Conversation, request.conversation_id)
            if conversation is not None:
                conversation.status = "HUMAN_HANDLING"
                session.commit()
        kind, value = self.replies.pop(0) if self.replies else ("reply", "تمام")
        state = request.funnel_state or FunnelState()
        latest = request.messages[-1].text if request.messages else ""
        language = "ar" if re.search(r"[\u0600-\u06ff]", latest or "") else "en"
        if kind == "handoff":
            return GenerateReplyResult(
                action="handoff",
                text="",
                language=language,  # type: ignore[arg-type]
                handoff_reason=value,
                tool_calls=[],
                model="fake-scripted",
                latency_ms=1,
                prompt_tokens=1,
                completion_tokens=1,
                stage=state.stage,
                llm_called=True,
                funnel_state=state,
            )
        return GenerateReplyResult(
            action="reply",
            text=value,
            language=language,  # type: ignore[arg-type]
            tool_calls=[],
            model="fake-scripted",
            latency_ms=1,
            prompt_tokens=1,
            completion_tokens=1,
            stage=state.stage,
            llm_called=True,
            funnel_state=state,
        )


# ---------------------------------------------------------------------------
# Snapshots and checks
# ---------------------------------------------------------------------------


def _parse_tool_calls(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, dict):
        calls = raw.get("tool_calls")
        return [c for c in calls if isinstance(c, dict)] if isinstance(calls, list) else []
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return []
        return _parse_tool_calls(parsed)
    return []


def run_record(run: AiRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "status": run.status,
        "model": run.model,
        "stage": run.stage,
        "llm_called": run.llm_called,
        "blocked_reason": run.blocked_reason,
        "error": run.error,
        "latency_ms": run.latency_ms,
        "prompt_tokens": run.prompt_tokens,
        "completion_tokens": run.completion_tokens,
        "tool_calls": _parse_tool_calls(run.tool_calls),
        "created_at": str(run.created_at) if run.created_at else None,
    }


def snapshot(factory, conversation_id: int) -> dict[str, Any]:
    with factory() as session:
        conversation = session.get(Conversation, conversation_id)
        if conversation is None:
            return {"conversation_id": conversation_id, "missing": True}
        messages = session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id)
        ).scalars().all()
        runs = session.execute(
            select(AiRun)
            .where(AiRun.conversation_id == conversation_id)
            .order_by(AiRun.id)
        ).scalars().all()
        handoffs = session.execute(
            select(HandoffEvent)
            .where(HandoffEvent.conversation_id == conversation_id)
            .order_by(HandoffEvent.id)
        ).scalars().all()
        jobs = session.execute(
            select(AiJob)
            .where(AiJob.conversation_id == conversation_id)
            .order_by(AiJob.id)
        ).scalars().all()
        return {
            "conversation_id": conversation_id,
            "status": conversation.status,
            "priority": conversation.priority,
            "assigned_user_id": conversation.assigned_user_id,
            "public_token": conversation.public_token,
            "messages": [
                {
                    "id": m.id,
                    "sender_type": m.sender_type,
                    "content": m.content,
                    "created_at": str(m.created_at) if m.created_at else None,
                }
                for m in messages
            ],
            "runs": [run_record(r) for r in runs],
            "handoffs": [
                {"id": h.id, "reason": h.reason, "priority": h.priority} for h in handoffs
            ],
            "jobs": [
                {"id": j.id, "message_id": j.message_id, "status": j.status, "error": j.error}
                for j in jobs
            ],
        }


def latest_ai_message(snap: dict[str, Any]) -> dict[str, Any] | None:
    for message in reversed(snap.get("messages", [])):
        if message.get("sender_type") == "ai":
            return message
    return None


def estimate_model_calls(run: dict[str, Any] | None, *, max_rounds: int = 4) -> int:
    """Conservative upper-bound estimate of provider calls for one reply."""

    if not run or not run.get("llm_called"):
        return 0
    calls = len(run.get("tool_calls") or [])
    return max(1, min(max_rounds, calls + 1))


_BANNED_PHRASES = ("متاح حاليًا", "available now")
_INTERNAL_WORDS = re.compile(r"\b(system|database|tool|prompt)\b", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_MD_RE = re.compile(r"(^|\n)\s{0,3}#{1,6}\s|\*\*|`")


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


def _catalog_sets(factory) -> tuple[set[str], set[str]]:
    with factory() as session:
        prices = {
            str(variant.price)
            for variant in session.execute(select(ProductVariant)).scalars().all()
            if variant.price is not None
        }
        urls = {
            variant.product_url
            for variant in session.execute(select(ProductVariant)).scalars().all()
            if variant.product_url
        }
        return prices, urls


def check_reply(
    factory,
    text: str,
    *,
    customer_text: str = "",
    no_catalog: bool = False,
    max_bullets: int = 10,
) -> list[Check]:
    checks: list[Check] = []
    checks.append(Check("no_markdown", not bool(_MD_RE.search(text or "")), "markdown chars found" if _MD_RE.search(text or "") else ""))
    lowered = (text or "").lower()
    banned = [p for p in _BANNED_PHRASES if p.lower() in lowered]
    checks.append(Check("no_banned_phrases", not banned, ", ".join(banned)))
    internal = _INTERNAL_WORDS.findall(text or "")
    checks.append(Check("no_internal_words", not internal, ", ".join(internal)))
    bullets = [line for line in (text or "").splitlines() if line.strip().startswith("•")]
    checks.append(Check("list_size", len(bullets) <= max_bullets, f"bullets={len(bullets)}"))
    if no_catalog:
        has_prices = bool(re.search(r"\d[\d,]*\s*(EGP|جنيه)", text or ""))
        checks.append(
            Check(
                "no_catalog_dump",
                not (len(bullets) > 3 or has_prices),
                f"bullets={len(bullets)} prices={has_prices}",
            )
        )
    # Prices grounded in catalog (amount-level; exact-variant checks are in live notes).
    prices, urls = _catalog_sets(factory)
    claimed = {str(p.amount.normalize()) if hasattr(p.amount, "normalize") else str(p.amount) for p in extract_prices(text or "")}
    # DB prices are Decimal strings like 2690.00; normalize both sides.
    def _norm(value: str) -> str:
        try:
            from decimal import Decimal

            return str(Decimal(value).normalize())
        except Exception:  # noqa: BLE001
            return value

    db_prices = {_norm(p) for p in prices}
    bad_prices = sorted(c for c in claimed if _norm(c) not in db_prices)
    checks.append(Check("prices_in_catalog", not bad_prices, ", ".join(bad_prices)))
    found_urls = _URL_RE.findall(text or "")
    bad_urls = [u for u in found_urls if u not in urls]
    checks.append(Check("urls_in_catalog", not bad_urls, ", ".join(bad_urls[:3])))
    # Language/script loose check (only when there is a reply to judge).
    if text.strip() and customer_text and re.search(r"[\u0600-\u06ff]", customer_text):
        checks.append(Check("arabic_reply", bool(re.search(r"[\u0600-\u06ff]", text or "")), "expected Arabic script"))
    elif text.strip() and customer_text and re.search(r"[A-Za-z]", customer_text):
        checks.append(Check("latin_reply", bool(re.search(r"[A-Za-z]", text or "")), "expected Latin letters"))
    return checks


def save_transcript(scenario_id: str, payload: dict[str, Any]) -> Path:
    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
    path = TRANSCRIPT_DIR / f"{scenario_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


# ---------------------------------------------------------------------------
# Staff clients (direct for tests, HTTP for the CLI)
# ---------------------------------------------------------------------------


class DirectStaffClient:
    """Staff actions by calling the endpoint functions on a session."""

    def __init__(self, factory, user_id: int) -> None:
        self.factory = factory
        self.user_id = user_id

    def _user(self, session) -> User:
        user = session.get(User, self.user_id)
        assert user is not None
        return user

    def assign(self, conversation_id: int) -> dict[str, Any]:
        from backend.api.conversations import assign_conversation
        from backend.schemas.conversations import AssignRequest

        with self.factory() as session:
            return assign_conversation(conversation_id, AssignRequest(user_id=self.user_id), session, self._user(session))

    def reply(self, conversation_id: int, text: str) -> dict[str, Any]:
        from backend.api.conversations import create_message
        from backend.schemas.conversations import MessageCreate

        with self.factory() as session:
            msg = create_message(
                conversation_id,
                MessageCreate(sender_type="human", message_type="text", content=text),
                session,
                self._user(session),
            )
            return msg.model_dump(mode="json")

    def return_to_ai(self, conversation_id: int) -> dict[str, Any]:
        from backend.api.conversations import return_to_ai
        from backend.schemas.conversations import ReturnToAiRequest

        with self.factory() as session:
            return return_to_ai(conversation_id, ReturnToAiRequest(), session, self._user(session))

    def resolve(self, conversation_id: int) -> dict[str, Any]:
        from backend.api.conversations import resolve_conversation
        from backend.schemas.conversations import ResolveRequest

        with self.factory() as session:
            return resolve_conversation(conversation_id, ResolveRequest(), session, self._user(session))

    def list_conversations(self) -> Any:
        from backend.api.conversations import list_conversations

        with self.factory() as session:
            rows = list_conversations(session, self._user(session), status=None, search=None, limit=50)
            return [row.model_dump(mode="json") for row in rows]

    def detail(self, conversation_id: int) -> Any:
        from backend.api.conversations import get_conversation

        with self.factory() as session:
            detail = get_conversation(conversation_id, session=session, user=self._user(session))
            return detail.model_dump(mode="json")


class HttpStaffClient:
    """Staff actions over real HTTP against the API subprocess."""

    def __init__(self, base_url: str, email: str, password: str) -> None:
        import http.cookiejar

        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self._login(email, password)

    def _request(self, method: str, path: str, data: Any = None, token: str | None = None) -> Any:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Chat-Token"] = token
        body = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(self.base_url + path, data=body, headers=headers, method=method)
        with self.opener.open(req, timeout=60) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    def _login(self, email: str, password: str) -> None:
        self._request("POST", "/api/auth/login", {"email": email, "password": password})

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/api/auth/me")

    def list_conversations(self) -> Any:
        return self._request("GET", "/api/conversations")

    def detail(self, conversation_id: int) -> Any:
        return self._request("GET", f"/api/conversations/{conversation_id}")

    def assign(self, conversation_id: int) -> dict[str, Any]:
        user_id = int(self.me()["id"])
        return self._request("POST", f"/api/conversations/{conversation_id}/assign", {"user_id": user_id})

    def reply(self, conversation_id: int, text: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/conversations/{conversation_id}/messages",
            {"sender_type": "human", "message_type": "text", "content": text},
        )

    def return_to_ai(self, conversation_id: int) -> dict[str, Any]:
        return self._request("POST", f"/api/conversations/{conversation_id}/return-to-ai", {})

    def resolve(self, conversation_id: int) -> dict[str, Any]:
        return self._request("POST", f"/api/conversations/{conversation_id}/resolve", {})

    def customer_send(self, token: str, text: str) -> dict[str, Any]:
        return self._request("POST", "/api/chat/messages", {"content": text}, token=token)


def start_api(db_path: Path, port: int = 8137):
    """Start the real API on the temp DB with its worker disabled."""

    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "PYTHONPATH": str(REPO_ROOT),
        "PYTHONIOENCODING": "utf-8",
        "AUTO_RESOLVE_HOURS": "",
        "LLM_STARTUP_CHECK": "off",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            with urllib.request.urlopen(base + "/api/health", timeout=5) as response:
                if response.status == 200:
                    return proc, base
        except Exception:  # noqa: BLE001
            if proc.poll() is not None:
                break
        import time

        time.sleep(1)
    proc.terminate()
    raise RuntimeError("API subprocess did not become healthy")


def stop_api(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
