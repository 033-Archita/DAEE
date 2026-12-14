import json
from unittest.mock import MagicMock, patch

import pytest

from app.llm.base import LLMError, StructuredOutputError, extract_json_object
from app.llm.openai_compatible import OpenAICompatibleProvider
from app.llm.base import ProviderUnavailableError
from app.llm.router import LLMRouter
from app.orchestration.daily_run import DailyRunService
from app.topics.models import TopicCandidate
from app.topics.repository import TopicRepository
from tests.fakes import make_store


def test_extract_json_strips_markdown_fences():
    assert extract_json_object('```json\n{"a": 1}\n```', provider="x") == {"a": 1}


def test_extract_json_accepts_leading_prose():
    assert extract_json_object('Sure! Here it is: {"a": 1}', provider="x") == {"a": 1}


def test_truncated_json_is_an_error_not_an_inner_object():
    truncated = '{"topics":[{"title":"A","summary":"s","category":"c"},{"title":"B","sum'
    with pytest.raises(StructuredOutputError):
        extract_json_object(truncated, provider="x")


def test_missing_structured_text_is_a_clear_error():
    with pytest.raises(StructuredOutputError, match="no structured text"):
        extract_json_object(None, provider="openrouter")


def test_non_json_http_body_becomes_provider_unavailable():
    provider = OpenAICompatibleProvider(name="x", api_key="k", model="m", endpoint="https://example.invalid")
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b"<html>bad gateway</html>"
    with patch("app.llm.openai_compatible.urlopen", return_value=response):
        with pytest.raises(ProviderUnavailableError):
            provider.generate("hi", task="t")


class _Health:
    def in_cooldown(self, name): return False
    def record_failure(self, *a, **k): pass
    def record_success(self, name): pass


class _Broken:
    name, is_configured = "broken", True
    def generate_structured(self, prompt, *, task): raise LLMError("boom")


class _Good:
    name, is_configured = "good", True
    def generate_structured(self, prompt, *, task): return {"ok": True}


def test_router_falls_through_on_any_llm_error():
    router = LLMRouter({"broken": _Broken(), "good": _Good()}, ("broken", "good"), _Health())
    assert router.generate_structured("p", task="t") == {"ok": True}


def _service():
    repo = make_store()
    topics = TopicRepository(repo)
    return repo, topics, DailyRunService(repo, topics)


def _candidate(n):
    return TopicCandidate(title=f"Topic {n}", summary="s", category="c", normalized_id=f"topic-{n}")


def test_release_returns_topics_to_end_of_pool_and_resets_day():
    repo, topics, service = _service()
    topics.add_to_pool([_candidate(i) for i in range(1, 5)])
    first = service.start("2026-08-09")
    service.mark_failed("2026-08-09", "LLMError")
    assert service.release("2026-08-09") == 3
    assert topics.pool_size() == 4
    again = service.start("2026-08-09")
    assert [t.normalized_id for t in again.topics] == ["topic-4", "topic-1", "topic-2"]  # failed topics rotated to the back
    assert first.topics[0].normalized_id == "topic-1"


def test_release_never_touches_completed_runs():
    repo, topics, service = _service()
    topics.add_to_pool([_candidate(i) for i in range(1, 4)])
    service.start("2026-08-09")
    service.mark_completed("2026-08-09")
    assert service.release("2026-08-09") == 0
    assert topics.pool_size() == 0


# ---- workflow degradation -------------------------------------------------
from datetime import datetime
from types import SimpleNamespace

from app.email.models import CuriosityStory
from app.orchestration.workflow import DailyWorkflow


def _workflow(*, research, news_error=False, rabbit_error=False):
    repo, topics, service = _service()
    topics.add_to_pool([_candidate(i) for i in range(1, 7)])
    sent = []

    def story(topic, brief):
        return CuriosityStory(title=topic.title, category="c", body="b", takeaway="t", sources=[])

    def news():
        if news_error:
            raise RuntimeError("tavily down")
        return []

    def rabbit(prompt, *, task):
        if rabbit_error:
            raise RuntimeError("llm down")
        return SimpleNamespace(text="Why?")

    services = SimpleNamespace(
        topic_generator=SimpleNamespace(refill_if_needed=lambda: []),
        daily_runs=service, store=repo,
        topic_researcher=SimpleNamespace(research=research),
        story_generator=SimpleNamespace(generate=story),
        news_researcher=SimpleNamespace(recent_developments=news),
        llm=SimpleNamespace(generate=rabbit),
        email_sender=SimpleNamespace(send_html=lambda **kw: (sent.append(kw) or kw["message_id"])),
    )
    return DailyWorkflow(services, timezone="Asia/Kolkata"), topics, sent


NOW = datetime(2026, 8, 9, 6, 0)


def test_one_bad_topic_news_and_rabbit_hole_do_not_cancel_the_email():
    def research(topic):
        if topic.normalized_id == "topic-2":
            raise RuntimeError("No usable sources found")
        return object()

    workflow, _, sent = _workflow(research=research, news_error=True, rabbit_error=True)
    result = workflow.run(NOW)
    assert result.status == "completed"
    assert len(sent) == 1 and sent[0]["html"].count("Takeaway:") == 2


def test_total_failure_returns_topics_to_pool():
    def research(topic):
        raise RuntimeError("search down")

    workflow, topics, sent = _workflow(research=research)
    with pytest.raises(RuntimeError):
        workflow.run(NOW)
    assert not sent
    assert topics.pool_size() == 6  # nothing was permanently consumed


def test_mongo_smembers_returns_what_sadd_stored():
    store = make_store()
    assert store.sadd("sent", "a", "b") == 2
    assert store.sadd("sent", "b", "c") == 1
    assert store.smembers("sent") == {"a", "b", "c"}
