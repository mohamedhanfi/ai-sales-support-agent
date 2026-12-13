"""Message deduplication (SID 4.4, 7.3).

Inbound channels retry: Telegram redelivers an update when the bot did not
acknowledge it, and a client may resend the same event. Every inbound message
therefore gets a stable ``external_message_id`` and the unique index on
``messages.external_message_id`` is the idempotency guarantee.

``external_message_key`` builds that id from the *channel*, the chat/session and
the provider's message id. Provider ids are only unique inside their chat (two
Telegram users can both send message 5), so the chat id is part of the key.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Message


def external_message_key(
    *,
    channel: str,
    chat_id: int | str,
    message_id: int | str,
) -> str:
    """Return the stable, globally unique id for one inbound message."""

    return f"{channel}:{chat_id}:{message_id}"


def is_duplicate(
    session: Session,
    *,
    channel: str,
    external_message_id: str | None,
) -> bool:
    """Return ``True`` if this inbound message was already stored.

    ``external_message_id`` already carries the channel prefix (see
    ``external_message_key``), so the lookup is a primary-key style lookup on
    the unique index. ``channel`` stays in the signature so callers must state
    the channel they are ingesting and cannot silently share a key.
    """

    if not external_message_id:
        return False

    if not external_message_id.startswith(f"{channel}:"):
        raise ValueError(
            f"external_message_id {external_message_id!r} does not belong to "
            f"channel {channel!r}"
        )

    existing = session.scalar(
        select(Message.id).where(
            Message.external_message_id == external_message_id,
        )
    )
    return existing is not None


__all__ = ["external_message_key", "is_duplicate"]
