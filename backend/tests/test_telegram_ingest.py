"""Telegram ingress idempotency (SID 4.4, 7.3).

Telegram redelivers an update when the bot did not acknowledge it, and two
ingress paths can see the same update at the same time. The business rule is:
one provider message becomes exactly one stored message and one AI job.

Telegram message ids are only unique inside a chat, so the stored key must
include the chat id; this suite pins both rules.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

import backend.channels.telegram as telegram_channel
from database.models import AiJob, Base, Message
from database.session import create_db_engine, get_session_factory

CHAT_ID = 4242
OTHER_CHAT_ID = 9999
TELEGRAM_USER_ID = 99


@pytest.fixture()
def factory(tmp_path, monkeypatch) -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'telegram-ingest.db'}")
    Base.metadata.create_all(engine)
    test_factory = get_session_factory(engine)

    @contextlib.contextmanager
    def scoped():
        session = test_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(telegram_channel, "session_scope", scoped)
    try:
        yield test_factory
    finally:
        engine.dispose()


def _update(
    *,
    chat_id: int = CHAT_ID,
    message_id: int = 7,
    text: str = "عايز أعرف سعر الشحن",
) -> dict:
    return {
        "message_id": message_id,
        "date": 0,
        "text": text,
        "chat": {"id": chat_id},
        "from": {"id": TELEGRAM_USER_ID, "first_name": "Test Customer"},
    }


def _counts(factory: sessionmaker[Session]) -> tuple[int, int]:
    with factory() as session:
        messages = session.scalar(select(func.count()).select_from(Message)) or 0
        jobs = session.scalar(select(func.count()).select_from(AiJob)) or 0
        return int(messages), int(jobs)


def test_redelivered_update_is_stored_once(factory) -> None:
    first = telegram_channel._ingest_telegram_message(_update())
    second = telegram_channel._ingest_telegram_message(_update())

    assert first is not None
    assert second is None
    assert _counts(factory) == (1, 1)


def test_redelivery_does_not_queue_a_second_ai_job(factory) -> None:
    for _ in range(3):
        telegram_channel._ingest_telegram_message(_update(message_id=11))

    assert _counts(factory) == (1, 1)


def test_same_message_id_in_two_chats_is_two_messages(factory) -> None:
    """Telegram message ids repeat across chats; they must not collide."""

    assert telegram_channel._ingest_telegram_message(_update()) is not None
    assert (
        telegram_channel._ingest_telegram_message(
            _update(chat_id=OTHER_CHAT_ID)
        )
        is not None
    )

    assert _counts(factory) == (2, 2)


def test_stored_key_carries_the_chat_and_channel(factory) -> None:
    telegram_channel._ingest_telegram_message(_update(message_id=5))

    with factory() as session:
        stored = session.scalars(select(Message)).one()
        assert stored.external_message_id == f"telegram:{CHAT_ID}:5"


def test_message_without_text_is_ignored(factory) -> None:
    update = _update()
    update["text"] = ""

    assert telegram_channel._ingest_telegram_message(update) is None
    assert _counts(factory) == (0, 0)


def test_there_is_only_one_telegram_ingress() -> None:
    """Polling is the single ingress; no unauthenticated webhook is exposed."""

    paths = {route.path for route in telegram_channel.router.routes}
    assert "/telegram/webhook" not in paths
