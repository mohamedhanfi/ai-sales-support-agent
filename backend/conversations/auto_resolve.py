"""Auto-resolve job for inactive conversations (SID 4.2, 4.4).

Closes conversations that have had no customer activity for
``AUTO_RESOLVE_HOURS``.
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.conversations.state_machine import transition
from database.models import Conversation
from database.models.base import utcnow
from database.session import session_scope

logger = logging.getLogger(__name__)


def resolve_inactive(
    session: Session,
    *,
    auto_resolve_hours: int,
) -> int:
    """Resolve ``AI_HANDLING`` conversations with no customer activity for
    ``auto_resolve_hours``. Returns the number of conversations resolved.

    SID 4.2 limits auto-resolve to ``AI_HANDLING``: a conversation that was
    handed off to staff stays open until a staff member resolves it.
    """

    if auto_resolve_hours <= 0:
        return 0

    cutoff = utcnow() - timedelta(hours=auto_resolve_hours)
    # A website session that was created but never messaged has no
    # ``last_customer_message_at``; fall back to the creation time so it does
    # not stay open forever.
    last_activity = func.coalesce(
        Conversation.last_customer_message_at,
        Conversation.started_at,
    )

    conversations = session.execute(
        select(Conversation).where(
            Conversation.status == "AI_HANDLING",
            last_activity < cutoff,
        )
    ).scalars().all()

    count = 0
    for conversation in conversations:
        decision = transition("AI_HANDLING", "auto_resolve")
        if decision.action != "set_resolved":
            continue
        conversation.status = decision.next_state or "RESOLVED"
        conversation.resolved_at = utcnow()
        count += 1

    if count:
        session.commit()

    return count


def auto_resolve_once(
    *,
    auto_resolve_hours: int,
    session_factory: Any = None,
) -> int:
    """Run one auto-resolve pass in its own session."""

    with session_scope(session_factory) as session:
        return resolve_inactive(session, auto_resolve_hours=auto_resolve_hours)


def run_auto_resolve_loop(
    stop_event: threading.Event,
    *,
    auto_resolve_hours: int,
    poll_seconds: float = 300.0,
    session_factory: Any = None,
) -> None:
    """Run the auto-resolve pass periodically until ``stop_event`` is set."""

    while not stop_event.is_set():
        try:
            resolved = auto_resolve_once(
                auto_resolve_hours=auto_resolve_hours,
                session_factory=session_factory,
            )
            if resolved:
                logger.info("Auto-resolved %d inactive conversation(s)", resolved)
        except Exception:  # noqa: BLE001 - the loop must survive one bad run
            logger.exception("Auto-resolve run failed")
        if stop_event.wait(poll_seconds):
            return


__all__ = ["auto_resolve_once", "resolve_inactive", "run_auto_resolve_loop"]
