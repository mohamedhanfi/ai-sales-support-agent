"""Auto-resolve job for inactive conversations (SID 4.2, 4.4).

Closes conversations that have had no customer activity for
``AUTO_RESOLVE_HOURS``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Conversation


def utcnow() -> datetime:
    """Return the current UTC time as a naive datetime."""

    return datetime.now(timezone.utc).replace(tzinfo=None)


def resolve_inactive(
    session: Session,
    *,
    auto_resolve_hours: int,
) -> int:
    """Resolve ``AI_HANDLING`` conversations with no customer activity for
    ``auto_resolve_hours``. Returns the number of conversations resolved."""

    if auto_resolve_hours <= 0:
        return 0

    cutoff = utcnow() - timedelta(hours=auto_resolve_hours)

    conversations = session.execute(
        select(Conversation).where(
            Conversation.status == "AI_HANDLING",
            Conversation.last_customer_message_at < cutoff,
        )
    ).scalars().all()

    count = 0
    for conversation in conversations:
        conversation.status = "RESOLVED"
        conversation.resolved_at = utcnow()
        count += 1

    if count:
        session.commit()

    return count
