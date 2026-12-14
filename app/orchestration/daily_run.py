"""Daily selection state, deliberately separate from future research/email work."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.memory.mongo import MongoRepository
from app.topics.models import TopicCandidate
from app.topics.repository import TopicRepository


class DailyRunError(RuntimeError):
    pass


@dataclass(frozen=True)
class DailyRun:
    date: str
    status: str
    topics: list[TopicCandidate]


class DailyRunService:
    """Reserves exactly three topics once; retries return the same reservation."""

    def __init__(self, store: MongoRepository, topics: TopicRepository) -> None:
        self._store, self._topics = store, topics

    @staticmethod
    def _key(date: str) -> str:
        return f"daily:run:{date}"

    @staticmethod
    def _lock_key(date: str) -> str:
        return f"daily:run-lock:{date}"

    @staticmethod
    def _delivery_lock_key(date: str) -> str:
        return f"daily:delivery-lock:{date}"

    def start(self, date: str) -> DailyRun:
        key = self._key(date)
        existing = self._store.hgetall(key)
        if existing:
            topics = [TopicCandidate.from_dict(item) for item in json.loads(existing.get("topics", "[]"))]
            if existing.get("status") != "failed" or topics:
                return DailyRun(date=date, status=existing["status"], topics=topics)
            self._store.delete(self._lock_key(date))
            self._store.delete(key)
        if not self._store.set(self._lock_key(date), "1", nx=True, ex=60 * 60 * 48):
            existing = self._store.hgetall(key)
            if existing:
                return DailyRun(date=date, status=existing["status"], topics=[TopicCandidate.from_dict(item) for item in json.loads(existing.get("topics", "[]"))])
            raise DailyRunError("A daily run is being initialized; retry shortly.")
        reserved: list[TopicCandidate] = []
        try:
            reserved = self._topics.reserve_topics(3)
            if len(reserved) != 3:
                raise DailyRunError("At least three unused topics are required before starting a daily run.")
            self._store.hset(key, mapping={"status": "started", "topics": json.dumps([item.as_dict() for item in reserved])})
        except Exception:
            if reserved:
                self._store.lpush(self._topics.pool_key, *(json.dumps(item.as_dict()) for item in reversed(reserved)))
            self._store.delete(self._lock_key(date))
            raise
        return DailyRun(date=date, status="started", topics=reserved)

    def mark_completed(self, date: str) -> DailyRun:
        run = self.start(date)
        if run.status == "completed":
            return run
        self._topics.mark_sent(run.topics)
        self._store.hset(self._key(date), mapping={"status": "completed"})
        return DailyRun(date=date, status="completed", topics=run.topics)

    def begin_email_delivery(self, date: str) -> bool:
        """Claim delivery once. An ambiguous in-progress send is never resent automatically."""
        run = self.start(date)
        state = self._store.hgetall(self._key(date))
        if run.status == "completed" or state.get("email_status") in {"sending", "sent"}:
            return False
        if not self._store.set(self._delivery_lock_key(date), "1", nx=True, ex=60 * 30):
            return False
        self._store.hset(self._key(date), mapping={"email_status": "sending"})
        return True

    def reset_for_resend(self, date: str) -> DailyRun:
        """Reset only delivery state while preserving today's reserved topics."""
        key = self._key(date)
        state = self._store.hgetall(key)
        topics_json = state.get("topics", "[]")
        topics = [TopicCandidate.from_dict(item) for item in json.loads(topics_json)]
        if not topics:
            return self.start(date)
        self._store.delete(self._delivery_lock_key(date))
        self._store.hset(
            key,
            mapping={
                "status": "started",
                "topics": topics_json,
                "email_status": "failed",
            },
        )
        return DailyRun(date=date, status="started", topics=topics)

    def mark_email_sent(self, date: str, gmail_message_id: str) -> None:
        self._store.hset(self._key(date), mapping={"email_status": "sent", "gmail_message_id": gmail_message_id})
        self._store.delete(self._delivery_lock_key(date))

    def mark_email_send_failed(self, date: str, reason: str) -> None:
        self._store.hset(self._key(date), mapping={"email_status": "failed", "email_failure_reason": reason[:500]})
        self._store.delete(self._delivery_lock_key(date))

    def release(self, date: str) -> int:
        """Return an unfinished day's topics to the END of the pool and reset the day.

        Without this, every failed day permanently consumed three topics. Appending to the
        end also rotates a problematic topic away from the front of the queue.
        """
        key = self._key(date)
        state = self._store.hgetall(key)
        if not state or state.get("status") == "completed" or state.get("email_status") == "sent":
            return 0
        topics = [TopicCandidate.from_dict(item) for item in json.loads(state.get("topics", "[]"))]
        if topics:
            self._topics.add_to_pool(topics)
        self._store.delete(key)
        self._store.delete(self._lock_key(date))
        self._store.delete(self._delivery_lock_key(date))
        return len(topics)

    def mark_failed(self, date: str, reason: str) -> DailyRun:
        key = self._key(date)
        state = self._store.hgetall(key)
        topics_json = state.get("topics", "[]")
        topics = [TopicCandidate.from_dict(item) for item in json.loads(topics_json)]
        if state.get("status") == "completed":
            return DailyRun(date=date, status="completed", topics=topics)
        self._store.hset(key, mapping={"status": "failed", "topics": topics_json, "failure_reason": reason[:500]})
        return DailyRun(date=date, status="failed", topics=topics)
