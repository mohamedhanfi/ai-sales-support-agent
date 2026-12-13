"""Telegram channel integration.

Receives messages from Telegram via long polling, maps them to conversations,
queues AI jobs, and sends replies back to Telegram.

There is exactly one ingress: ``start_telegram_polling``. The app runs a single
API process (SID 4.4), so polling is enough and no public webhook endpoint has
to be exposed or authenticated.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.api.auth import get_current_user
from backend.conversations.dedupe import external_message_key, is_duplicate
from backend.core.config import settings
from database.models import AiJob, Conversation, Customer, Message, User
from database.models.base import utcnow
from database.session import session_scope

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/telegram", tags=["telegram"])

TELEGRAM_API_BASE = "https://api.telegram.org/bot{token}"

# Send budget per attempt. Telegram normally answers in well under a second;
# 10 s keeps three attempts from blocking the Inbox request for minutes.
SEND_TIMEOUT_SECONDS = 10.0
DELIVERY_RETRY_SECONDS: tuple[float, ...] = (1.0, 3.0)
DELIVERY_ERROR_MAX_CHARS = 500


def _telegram_api_url(endpoint: str) -> str:
    """Build the Telegram API URL for an endpoint."""

    token = settings.telegram_bot_token
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is not configured")
    return f"{TELEGRAM_API_BASE.format(token=token)}/{endpoint}"


async def send_telegram_message(chat_id: int | str, text: str) -> dict:
    """Send a message to a Telegram chat."""

    url = _telegram_api_url("sendMessage")
    async with httpx.AsyncClient(timeout=SEND_TIMEOUT_SECONDS) as client:
        response = await client.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text,
            },
        )
        response.raise_for_status()
        return response.json()


def _get_or_create_customer(
    session: Session,
    telegram_user_id: int,
    username: str | None,
    first_name: str | None,
) -> Customer:
    """Get or create a Customer for a Telegram user."""

    external_id = f"telegram:{telegram_user_id}"
    customer = session.execute(
        select(Customer).where(Customer.external_customer_id == external_id)
    ).scalar_one_or_none()

    if customer is None:
        display_name = first_name or username or f"Telegram User {telegram_user_id}"
        customer = Customer(
            external_customer_id=external_id,
            display_name=display_name,
        )
        session.add(customer)
        session.flush()

    return customer


def _get_or_create_conversation(
    session: Session,
    customer: Customer,
    telegram_chat_id: int,
) -> Conversation:
    """Get or create a Conversation for a Telegram chat."""

    external_chat_id = str(telegram_chat_id)
    conversation = session.execute(
        select(Conversation).where(
            Conversation.customer_id == customer.id,
            Conversation.channel == "telegram",
            Conversation.external_conversation_id == external_chat_id,
            Conversation.status != "RESOLVED",
        )
    ).scalar_one_or_none()

    if conversation is None:
        conversation = Conversation(
            customer_id=customer.id,
            channel="telegram",
            external_conversation_id=external_chat_id,
            status="AI_HANDLING",
        )
        session.add(conversation)
        session.flush()

    return conversation


def _save_customer_message(
    session: Session,
    conversation: Conversation,
    telegram_message_id: int,
    text: str,
) -> Message:
    """Save the incoming customer message.

    The external id is ``telegram:<chat_id>:<message_id>``: Telegram message
    ids repeat across chats, so the chat id must be part of the key. The unique
    index on ``messages.external_message_id`` makes this write idempotent.
    """

    external_msg_id = external_message_key(
        channel="telegram",
        chat_id=conversation.external_conversation_id or "unknown",
        message_id=telegram_message_id,
    )
    message = Message(
        conversation_id=conversation.id,
        sender_type="customer",
        message_type="text",
        content=text,
        message_status="received",
        external_message_id=external_msg_id,
    )
    session.add(message)
    session.flush()

    conversation.last_customer_message_at = utcnow()
    conversation.updated_at = utcnow()

    return message


def _ingest_telegram_message(message: dict) -> int | None:
    """Store one inbound Telegram message and queue its AI job.

    Returns the stored message id, or ``None`` when the update is a duplicate or
    carries no usable text/chat. Both ingress paths (long polling today, a
    webhook if one is ever added) must call this function so idempotency and
    side effects cannot drift apart.
    """

    chat = message.get("chat", {})
    chat_id = chat.get("id")
    if chat_id is None:
        logger.warning("Telegram: no chat_id in message")
        return None

    text = message.get("text")
    if not text:
        logger.debug("Telegram: no text in message")
        return None

    from_user = message.get("from", {})
    telegram_user_id = from_user.get("id", chat_id)
    username = from_user.get("username")
    first_name = from_user.get("first_name")
    telegram_message_id = message.get("message_id", 0)

    external_msg_id = external_message_key(
        channel="telegram",
        chat_id=chat_id,
        message_id=telegram_message_id,
    )

    try:
        with session_scope() as session:
            # Cheap pre-check: skip the whole write for a redelivered update.
            if is_duplicate(
                session,
                channel="telegram",
                external_message_id=external_msg_id,
            ):
                logger.info(
                    "Telegram: duplicate update ignored (chat %s, message %s)",
                    chat_id,
                    telegram_message_id,
                )
                return None

            customer = _get_or_create_customer(
                session, telegram_user_id, username, first_name
            )
            conversation = _get_or_create_conversation(session, customer, chat_id)
            stored = _save_customer_message(
                session, conversation, telegram_message_id, text
            )
            session.add(
                AiJob(message_id=stored.id, conversation_id=conversation.id)
            )
            stored_id = stored.id
            conversation_id = conversation.id
    except IntegrityError:
        # Two delivery paths raced on the same update: the unique index kept
        # exactly one row, so this one is a duplicate by definition.
        logger.info(
            "Telegram: concurrent duplicate ignored (chat %s, message %s)",
            chat_id,
            telegram_message_id,
        )
        return None

    logger.info(
        "Telegram: saved message %d (len=%d) to conversation %d, job queued",
        stored_id,
        len(text),
        conversation_id,
    )
    return stored_id


@router.post("/send/{chat_id}")
async def send_message(
    chat_id: int,
    text: str,
    user: Annotated[User, Depends(get_current_user)],
) -> dict:
    """Send a message to a Telegram chat (staff-only test helper).

    Requires a staff session so the bot cannot be used as an open relay. The
    Telegram error is logged without the bot token and never echoed back.
    """

    if not settings.telegram_bot_token:
        raise HTTPException(status_code=503, detail="Telegram not configured")
    if not text.strip():
        raise HTTPException(status_code=422, detail="text is required")

    try:
        result = await send_telegram_message(chat_id, text)
        return {"ok": True, "result": result}
    except Exception as error:  # noqa: BLE001 - never leak the API URL/token
        logger.error(
            "Failed to send Telegram message to chat %s: %s",
            chat_id,
            _telegram_error_text(error),
        )
        raise HTTPException(status_code=502, detail="Telegram send failed")


__all__ = [
    "router",
    "send_telegram_message",
    "deliver_telegram_message",
    "start_telegram_polling",
]


def _send_telegram_message_sync(chat_id: int | str, text: str) -> dict:
    """Send a message to a Telegram chat (sync version for the worker/Inbox)."""

    token = settings.telegram_bot_token
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is not configured")

    url = f"{TELEGRAM_API_BASE.format(token=token)}/sendMessage"
    with httpx.Client(timeout=SEND_TIMEOUT_SECONDS) as client:
        response = client.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text,
            },
        )
        response.raise_for_status()
        return response.json()


def _scrub_secret(text: str) -> str:
    """Remove the bot token before an error reaches logs or the Inbox."""

    token = settings.telegram_bot_token
    if token:
        text = text.replace(token, "<redacted>")
    return text


def _telegram_error_text(error: Exception) -> str:
    """Return a short, staff-readable reason for a failed send.

    ``httpx`` puts the request URL (which contains the bot token) in the
    exception text, so every branch is scrubbed before it is logged or stored.
    """

    if isinstance(error, httpx.HTTPStatusError):
        try:
            payload = error.response.json()
        except Exception:  # noqa: BLE001 - the body may not be JSON
            payload = {}
        description = (
            payload.get("description") if isinstance(payload, dict) else None
        )
        if description:
            return _scrub_secret(str(description))[:DELIVERY_ERROR_MAX_CHARS]
        return f"HTTP {error.response.status_code}"
    text = f"{type(error).__name__}: {error}"
    return _scrub_secret(text)[:DELIVERY_ERROR_MAX_CHARS]


def _retry_after_seconds(error: Exception, fallback: float) -> float:
    """Honour Telegram's ``retry_after`` when it asks us to slow down."""

    if not isinstance(error, httpx.HTTPStatusError):
        return fallback
    try:
        parameters = error.response.json().get("parameters") or {}
        retry_after = float(parameters.get("retry_after", 0))
    except Exception:  # noqa: BLE001 - malformed rate-limit body
        return fallback
    # Keep one bad response from stalling the Inbox for minutes.
    return min(max(retry_after, fallback), 10.0) if retry_after else fallback


def _fail_message(session: Session, message: Message, error: str) -> bool:
    message.message_status = "failed"
    message.delivery_error = error[:DELIVERY_ERROR_MAX_CHARS]
    session.commit()
    return False


def deliver_telegram_message(
    session: Session,
    message_id: int,
    *,
    retry_delays: tuple[float, ...] | None = None,
    sleep: Any = time.sleep,
) -> bool:
    """Send one saved AI/human message to its Telegram chat (sync).

    The row moves ``queued`` -> ``sending`` -> ``sent``/``failed``. Delivery is
    retried inside the call, so a message that is already ``sent`` is never
    sent again. The caller applies the conversation-level fallback with
    ``register_delivery_failure`` when this returns ``False``.
    """

    message = session.get(Message, message_id)
    if message is None or message.sender_type not in ("ai", "human"):
        return False

    if message.message_status == "sent":
        return True
    if message.message_status not in ("queued", "sending"):
        return False

    conversation = session.get(Conversation, message.conversation_id)
    if conversation is None or conversation.channel != "telegram":
        return False

    content = (message.content or "").strip()
    if not content:
        return _fail_message(session, message, "empty message")

    if not settings.telegram_bot_token:
        return _fail_message(
            session, message, "TELEGRAM_BOT_TOKEN is not configured"
        )

    if conversation.external_conversation_id is None:
        return _fail_message(session, message, "missing telegram chat id")

    try:
        chat_id = int(conversation.external_conversation_id)
    except (TypeError, ValueError):
        return _fail_message(session, message, "invalid telegram chat id")

    delays = DELIVERY_RETRY_SECONDS if retry_delays is None else retry_delays

    message.message_status = "sending"
    message.delivery_error = None
    session.commit()

    for attempt in range(len(delays) + 1):
        try:
            _send_telegram_message_sync(chat_id, content)
        except Exception as error:  # noqa: BLE001 - any send failure is retryable
            logger.warning(
                "Telegram send failed for message %d (attempt %d/%d): %s",
                message.id,
                attempt + 1,
                len(delays) + 1,
                _telegram_error_text(error),
            )
            if attempt < len(delays):
                sleep(_retry_after_seconds(error, delays[attempt]))
                continue
            return _fail_message(session, message, _telegram_error_text(error))
        else:
            message.message_status = "sent"
            message.delivery_error = None
            session.commit()
            return True

    return False


def start_telegram_polling(stop_event: threading.Event) -> None:
    """Poll Telegram for updates (the only Telegram ingress).

    Runs in a background thread started by the app lifespan when
    ``TELEGRAM_BOT_TOKEN`` is set. ``getUpdates`` is acknowledged with an
    ``offset``; a redelivered update is still handled by
    ``_ingest_telegram_message`` in case the offset was lost on restart.
    """

    token = settings.telegram_bot_token
    if not token:
        logger.warning("Telegram polling not started: TELEGRAM_BOT_TOKEN not set")
        return

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    offset = 0
    logger.info("Telegram polling started")

    while not stop_event.is_set():
        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.get(url, params={"offset": offset, "timeout": 5})
                response.raise_for_status()
                response.encoding = "utf-8"
                data = response.json()

            if not data.get("ok"):
                continue

            results = data.get("result", [])
            if results:
                logger.info("Telegram: received %d update(s)", len(results))

            for update in results:
                offset = max(offset, update.get("update_id", 0) + 1)
                message = update.get("message")
                if message and message.get("text"):
                    chat_id_log = message.get("chat", {}).get("id")
                    text_log = message["text"]
                    logger.info(
                        "Telegram: message from chat %s text=%r",
                        chat_id_log,
                        text_log[:80],
                    )
                    _process_telegram_message(message)

        except Exception as error:  # noqa: BLE001 - keep the poller alive
            if not stop_event.is_set():
                logger.warning(
                    "Telegram polling error: %s", _telegram_error_text(error)
                )
                time.sleep(5)


def _process_telegram_message(message: dict) -> None:
    """Process a single Telegram message (used by polling)."""

    _ingest_telegram_message(message)
