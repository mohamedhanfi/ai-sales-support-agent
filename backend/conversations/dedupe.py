"""Message deduplication (SID 4.4, 7.3).

Checks whether an inbound message has already been processed by looking up
``external_message_id`` per channel.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Message


def is_duplicate(
    session: Session,
    *,
    channel: str,
    external_message_id: str | None,
) -> bool:
    """Return ``True`` if a message with this ``external_message_id`` already
    exists for the given channel."""

    if not external_message_id:
        return False

    existing = session.scalar(
        select(Message).where(
            Message.external_message_id == external_message_id,
        )
    )
    return existing is not None
