import pytest

from app.orchestration.daily_run import DailyRunError, DailyRunService
from app.topics.deduplication import normalize_topic_id
from app.topics.generator import TopicGenerator
from app.topics.models import TopicCandidate
from app.topics.repository import TopicRepository
from tests.fakes import make_store


def repositories():
    store = make_store()
    return store, TopicRepository(store)


class FakeRouter:
    def __init__(self, payload): self.payload, self.calls = payload, 0
    def generate_structured(self, prompt, *, task): self.calls += 1; return self.payload


def candidate(number):
    return TopicCandidate(title=f"Topic {number}", summary="Why it is interesting", category="History", normalized_id=f"topic-{number}")


def test_normalization_collapses_title_variations():
    assert normalize_topic_id("Kaprekar’s Constant!") == "kaprekars-constant"
    assert normalize_topic_id("  KAPREKAR'S---constant ") == "kaprekars-constant"


def test_refill_excludes_sent_and_duplicate_candidates():
    _, topics = repositories()
    topics.mark_sent([TopicCandidate("Cobra Effect", "x", "Economics", "cobra-effect")])
    router = FakeRouter({"topics": [
        {"title": "Cobra effect", "summary": "duplicate", "category": "Economics"},
        {"title": "Kaprekar's constant", "summary": "number puzzle", "category": "Mathematics"},
        {"title": "Kaprekar’s Constant", "summary": "same topic", "category": "Mathematics"},
        {"title": "The Dvorak keyboard", "summary": "layout history", "category": "Design"},
    ]})

    created = TopicGenerator(router, topics, pool_size=5, low_watermark=2).refill_if_needed()

    assert [item.normalized_id for item in created] == ["kaprekars-constant", "the-dvorak-keyboard"]
    assert topics.pool_size() == 2
    assert router.calls == 1
    assert TopicGenerator(router, topics, pool_size=5, low_watermark=1).refill_if_needed() == []


def test_daily_run_reserves_exactly_three_and_is_idempotent():
    store, topics = repositories()
    topics.add_to_pool([candidate(1), candidate(2), candidate(3)])
    service = DailyRunService(store, topics)

    first = service.start("2026-08-09")
    retry = service.start("2026-08-09")

    assert len(first.topics) == 3
    assert retry.topics == first.topics
    assert topics.pool_size() == 0
    assert service.mark_failed("2026-08-09", "LLMs unavailable").topics == first.topics
    completed = service.mark_completed("2026-08-09")
    assert completed.status == "completed"
    assert {item.normalized_id for item in first.topics} == topics.sent_ids()


def test_daily_run_returns_partial_reservation_to_pool():
    store, topics = repositories()
    topics.add_to_pool([candidate(1), candidate(2)])
    service = DailyRunService(store, topics)

    with pytest.raises(DailyRunError, match="At least three"):
        service.start("2026-08-09")

    assert topics.pool_size() == 2
    assert store.get(service._lock_key("2026-08-09")) is None


def test_failed_empty_run_can_retry_after_topics_are_available():
    store, topics = repositories()
    service = DailyRunService(store, topics)
    service.mark_failed("2026-08-09", "provider unavailable")
    topics.add_to_pool([candidate(1), candidate(2), candidate(3)])

    retried = service.start("2026-08-09")

    assert retried.status == "started"
    assert len(retried.topics) == 3


def test_email_delivery_claim_prevents_duplicate_send_attempts():
    store, topics = repositories()
    topics.add_to_pool([candidate(1), candidate(2), candidate(3)])
    service = DailyRunService(store, topics)
    service.start("2026-08-09")

    assert service.begin_email_delivery("2026-08-09") is True
    assert service.begin_email_delivery("2026-08-09") is False
    service.mark_email_send_failed("2026-08-09", "network error")
    assert service.begin_email_delivery("2026-08-09") is True


def test_reset_for_resend_preserves_topics_and_clears_sent_state():
    store, topics = repositories()
    topics.add_to_pool([candidate(1), candidate(2), candidate(3)])
    service = DailyRunService(store, topics)
    original = service.start("2026-08-09")
    service.mark_completed("2026-08-09")

    reset = service.reset_for_resend("2026-08-09")
    state = store.hgetall("daily:run:2026-08-09")

    assert reset.status == "started"
    assert reset.topics == original.topics
    assert state["status"] == "started"
    assert state["email_status"] == "failed"
