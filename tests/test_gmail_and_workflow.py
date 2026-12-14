import smtplib
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.email.smtp import EmailError, SmtpSender
from app.llm.base import LLMResponse
from app.orchestration.workflow import DailyWorkflow
from app.research.models import Source
from app.story.models import CuriosityStory
from app.topics.models import TopicCandidate


def test_smtp_sender_logs_in_and_sends_html():
    sender = SmtpSender(user="me@gmail.com", app_password="abcd efgh ijkl mnop", recipient="you@example.com")
    with patch("app.email.smtp.smtplib.SMTP_SSL") as smtp:
        server = smtp.return_value.__enter__.return_value
        assert sender.send_html(subject="Test", html="<h1>Hello</h1>", message_id="<test@example.com>") == "<test@example.com>"
    server.login.assert_called_once_with("me@gmail.com", "abcdefghijklmnop")
    assert server.send_message.call_args.args[0]["To"] == "you@example.com"


def test_smtp_auth_error_does_not_leak_password():
    sender = SmtpSender(user="me@gmail.com", app_password="secret-value", recipient=None)
    with patch("app.email.smtp.smtplib.SMTP_SSL") as smtp:
        smtp.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"bad")
        with pytest.raises(EmailError) as raised:
            sender.send_html(subject="x", html="y", message_id="<m>")
    assert "secret-value" not in str(raised.value)


def test_smtp_sender_requires_configuration():
    with pytest.raises(EmailError):
        SmtpSender(user=None, app_password=None, recipient=None).send_html(subject="x", html="y", message_id="<m>")


class FakeDailyRuns:
    def __init__(self, run): self.run, self.completed, self.sent = run, False, False
    def start(self, date): return self.run
    def begin_email_delivery(self, date): return True
    def mark_email_sent(self, date, message_id): self.sent = message_id
    def mark_completed(self, date): self.completed = True
    def mark_failed(self, date, reason): raise AssertionError("unexpected failure")


def test_workflow_completes_after_one_safe_email_delivery():
    topic = TopicCandidate("Topic", "Summary", "History", "topic")
    run = SimpleNamespace(status="started", topics=[topic, topic, topic])
    daily_runs = FakeDailyRuns(run)
    source = Source("Source", "https://example.com", "")
    services = SimpleNamespace(
        topic_generator=SimpleNamespace(refill_if_needed=lambda: []),
        daily_runs=daily_runs,
        store=SimpleNamespace(hgetall=lambda key: {}),
        topic_researcher=SimpleNamespace(research=lambda topic: SimpleNamespace()),
        story_generator=SimpleNamespace(generate=lambda topic, brief: CuriosityStory(topic.title, topic.category, "A story.", "A takeaway.", [source])),
        news_researcher=SimpleNamespace(recent_developments=lambda: []),
        llm=SimpleNamespace(generate=lambda prompt, task: LLMResponse("Why this?", "fake", "fake", {})),
        email_sender=SimpleNamespace(send_html=lambda **kwargs: "gmail-123"),
    )

    result = DailyWorkflow(services, timezone="Asia/Kolkata").run(datetime(2026, 8, 11, 5, tzinfo=UTC))

    assert result.status == "completed"
    assert daily_runs.sent == "gmail-123"
    assert daily_runs.completed is True
