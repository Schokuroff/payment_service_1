"""Пачка outbox: published_at только после подтверждения брокера (architecture.md, связи 5 и 6)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.models import OutboxEvent
from app.services.outbox import OutboxService
from tests.fakes import FakePublisher, FakeUnitOfWork


def add_events(uow: FakeUnitOfWork, count: int) -> list[OutboxEvent]:
    start = datetime.now(UTC)
    events = [
        OutboxEvent(
            id=uuid4(),
            aggregate_id=uuid4(),
            event_type="payment.created",
            payload={"n": n},
            created_at=start + timedelta(seconds=n),
            published_at=None,
        )
        for n in range(count)
    ]
    uow.db.outbox.update({event.id: event for event in events})
    return events


async def test_publishes_oldest_batch_and_marks_published() -> None:
    uow, publisher = FakeUnitOfWork(), FakePublisher()
    events = add_events(uow, 3)

    result = await OutboxService(uow, publisher).publish_pending(batch_size=2)

    assert (result.taken, result.published, result.failed) == (2, 2, 0)
    assert [message_id for _, message_id in publisher.published] == [str(e.id) for e in events[:2]]
    assert [e.published_at is not None for e in events] == [True, True, False]


async def test_unconfirmed_event_stays_for_next_cycle() -> None:
    uow = FakeUnitOfWork()
    events = add_events(uow, 2)
    publisher = FakePublisher(failing={str(events[0].id)})

    result = await OutboxService(uow, publisher).publish_pending(batch_size=10)

    assert (result.taken, result.published, result.failed) == (2, 1, 1)
    assert events[0].published_at is None
    assert events[1].published_at is not None


async def test_empty_outbox_takes_nothing() -> None:
    result = await OutboxService(FakeUnitOfWork(), FakePublisher()).publish_pending(batch_size=10)

    assert (result.taken, result.published) == (0, 0)
