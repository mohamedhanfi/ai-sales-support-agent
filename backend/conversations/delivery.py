"""Channel delivery status rules (SID 4.4, 6.1, 7.2).

Website messages are not delivered through an external service: the widget
reads them from the database by polling. An AI or human reply in a website
conversation is therefore ``sent`` as soon as it is saved.

WhatsApp messages go through the Cloud API, so they are saved as ``queued``
and only become ``sent`` or ``failed`` after the channel adapter calls the
send API (Phase 6).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Conversation, Message

WEBSITE_CHANNEL = "website"
OUTBOUND_SENDERS = ("ai", "human")


def stored_message_status(
    channel: str,
    sender_type: str,
    *,
    requested: str = "received",
) -> str:
    """Return the status an outbound message is saved with."""

    if sender_type not in OUTBOUND_SENDERS:
        return requested
    return "sent" if channel == WEBSITE_CHANNEL else "queued"


def fail_interrupted_queued_messages(session: Session) -> int:
    """Mark queued WhatsApp messages as failed after a restart (SID 4.4).

    They are not re-sent automatically. Website messages are never ``queued``,
    so this only touches WhatsApp conversations.
    """

    messages = (
        session.execute(
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Message.message_status == "queued",
                Conversation.channel == "whatsapp",
            )
        )
        .scalars()
        .all()
    )
    for message in messages:
        message.message_status = "failed"
        message.delivery_error = "interrupted"
    if messages:
        session.commit()
    return len(messages)


__all__ = [
    "OUTBOUND_SENDERS",
    "WEBSITE_CHANNEL",
    "fail_interrupted_queued_messages",
    "stored_message_status",
]
