"""Channel delivery status rules (SID 4.4, 6.1, 7.2).

Website messages are not delivered through an external service: the widget
reads them from the database by polling. An AI or human reply in a website
conversation is therefore ``sent`` as soon as it is saved.

Telegram and WhatsApp messages go through an external API, so they are saved
as ``queued`` and only become ``sent`` or ``failed`` after the channel adapter
calls the send API. While the HTTP call is in flight the adapter marks them
``sending`` so a restart can tell an unfinished send from a finished one.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.conversations.handoff import build_handoff_event
from database.models import Conversation, Message
from database.models.base import utcnow

WEBSITE_CHANNEL = "website"
TELEGRAM_CHANNEL = "telegram"
WHATSAPP_CHANNEL = "whatsapp"
EXTERNAL_CHANNELS = (TELEGRAM_CHANNEL, WHATSAPP_CHANNEL)
OUTBOUND_SENDERS = ("ai", "human")
UNFINISHED_DELIVERY_STATUSES = ("queued", "sending")

CHANNEL_LABELS_AR = {
    TELEGRAM_CHANNEL: "تليجرام",
    WHATSAPP_CHANNEL: "واتساب",
    WEBSITE_CHANNEL: "الموقع",
}


def stored_message_status(
    channel: str,
    sender_type: str,
    *,
    requested: str = "received",
) -> str:
    """Return the status an outbound message is saved with."""

    if sender_type not in OUTBOUND_SENDERS:
        return requested
    # Website replies are delivered by the database poll, so they are already
    # sent. Every external channel starts queued and waits for its adapter.
    return "sent" if channel == WEBSITE_CHANNEL else "queued"


def fail_interrupted_queued_messages(session: Session) -> int:
    """Mark unfinished external deliveries as failed after a restart (SID 4.4).

    They are not re-sent automatically: a crash may have sent the message
    before the response arrived, so retrying blindly could duplicate it. The
    Inbox shows the failed row and staff decides what to do next.
    """

    messages = (
        session.execute(
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Message.message_status.in_(UNFINISHED_DELIVERY_STATUSES),
                Conversation.channel.in_(EXTERNAL_CHANNELS),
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


def register_delivery_failure(
    session: Session,
    conversation_id: int,
    *,
    reason: str | None = None,
) -> bool:
    """Put a conversation in the staff attention queue after a failed send.

    A delivery failure is not a conversation failure: the failed message keeps
    its own ``failed`` status and error, the conversation stays open, and a
    ``system_error`` handoff makes it visible in the Inbox. Returns ``True``
    when a new handoff event was recorded.
    """

    conversation = session.get(Conversation, conversation_id)
    if conversation is None or conversation.status in ("NEEDS_ATTENTION", "RESOLVED"):
        return False

    event = build_handoff_event(
        conversation.id,
        "system_error",
        triggered_by="system",
    )
    session.add(event)
    conversation.status = "NEEDS_ATTENTION"
    conversation.priority = event.priority
    conversation.updated_at = utcnow()

    label = CHANNEL_LABELS_AR.get(conversation.channel, conversation.channel)
    detail = f" ({reason})" if reason else ""
    session.add(
        Message(
            conversation_id=conversation.id,
            sender_type="system",
            message_type="text",
            content=(
                f"تعذّر إرسال الرد على {label}{detail}. "
                "راجع الرسالة وحاول تاني."
            ),
            message_status="sent",
        )
    )
    session.commit()
    return True


__all__ = [
    "EXTERNAL_CHANNELS",
    "OUTBOUND_SENDERS",
    "TELEGRAM_CHANNEL",
    "UNFINISHED_DELIVERY_STATUSES",
    "WEBSITE_CHANNEL",
    "WHATSAPP_CHANNEL",
    "fail_interrupted_queued_messages",
    "register_delivery_failure",
    "stored_message_status",
]
