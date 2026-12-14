from unittest.mock import Mock

import pytest

from app.llm.base import LLMResponse, ProviderUnavailableError, RateLimitError
from app.llm.cloudflare import CloudflareWorkersAIProvider
from app.llm.gemini import GeminiProvider
from app.llm.openai_compatible import OpenAICompatibleProvider
from app.llm.providers import openrouter
from app.llm.router import LLMRouter
from app.memory.health import ProviderHealthRepository
from tests.fakes import make_store


def test_openai_compatible_provider_supports_structured_output() -> None:
    provider = OpenAICompatibleProvider(name="openrouter", api_key="test", model="test-model", endpoint="https://example.test")
    provider.generate = Mock(return_value=LLMResponse(text='{"topics": []}', provider="openrouter", model="test-model", usage={}))

    assert provider.generate_structured("prompt", task="topic_generation") == {"topics": []}


def test_openrouter_provider_uses_api_endpoint_and_attribution_headers() -> None:
    provider = openrouter("test-key", "openrouter/free")

    assert provider._endpoint == "https://openrouter.ai/api/v1/chat/completions"
    assert provider._extra_headers["HTTP-Referer"] == "https://github.com/033-Archita/DAEE"
    assert provider._extra_headers["X-OpenRouter-Title"] == "Daily Curiosity Agent"


def test_gemini_provider_returns_text(monkeypatch) -> None:
    import json

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps({
                "candidates": [{"content": {"parts": [{"text": "GEMINI_OK"}]}}],
                "usageMetadata": {"promptTokenCount": 2, "candidatesTokenCount": 3, "totalTokenCount": 5},
            }).encode()

    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["key"] = request.headers["X-goog-api-key"]
        captured["payload"] = json.loads(request.data)
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("app.llm.gemini.urlopen", fake_urlopen)
    provider = GeminiProvider(api_key="test-key", model="gemini-3.5-flash-lite")

    result = provider.generate("Reply with exactly: GEMINI_OK", task="test")

    assert result.text == "GEMINI_OK"
    assert result.provider == "gemini"
    assert "gemini-3.5-flash-lite" in captured["url"]
    assert captured["key"] == "test-key"
    assert captured["timeout"] == 20


def test_gemini_provider_requests_json_for_structured_output(monkeypatch) -> None:
    import json

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps({"candidates": [{"content": {"parts": [{"text": '{"topics": []}'}]}}]}).encode()

    captured = {}

    def fake_urlopen(request, timeout):
        captured["payload"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr("app.llm.gemini.urlopen", fake_urlopen)
    provider = GeminiProvider(api_key="test-key", model="gemini-3.5-flash-lite")

    assert provider.generate_structured("Return topics", task="topic_generation") == {"topics": []}
    assert captured["payload"]["generationConfig"]["responseMimeType"] == "application/json"


def test_openai_compatible_provider_rejects_null_content(monkeypatch) -> None:
    import json

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps({"choices": [{"message": {"content": None}}], "usage": {}}).encode()

    monkeypatch.setattr("app.llm.openai_compatible.urlopen", lambda request, timeout: Response())
    provider = OpenAICompatibleProvider(name="openrouter", api_key="test", model="test-model", endpoint="https://example.test")

    with pytest.raises(ProviderUnavailableError, match="no text content"):
        provider.generate("Hello", task="topic_generation")


def test_cloudflare_provider_parses_workers_ai_response(monkeypatch) -> None:
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return b'{"success":true,"result":{"response":"A test curiosity."}}'

    monkeypatch.setattr("app.llm.cloudflare.urlopen", lambda request, timeout: Response())
    provider = CloudflareWorkersAIProvider(account_id="account", api_token="token", model="@cf/meta/llama-3.1-8b-instruct")

    response = provider.generate("Tell me something", task="test")

    assert response.text == "A test curiosity."
    assert response.provider == "cloudflare"


def test_cloudflare_provider_requests_json_mode_for_structured_generation(monkeypatch) -> None:
    import json

    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return b'{"success":true,"result":{"response":"{\\"topics\\": []}"}}'

    captured = {}
    def fake_urlopen(request, timeout):
        captured["payload"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr("app.llm.cloudflare.urlopen", fake_urlopen)
    provider = CloudflareWorkersAIProvider(account_id="account", api_token="token", model="@cf/meta/llama-3.1-8b-instruct")

    assert provider.generate_structured("Return a topic object", task="topic_generation") == {"topics": []}
    assert captured["payload"]["messages"] == [{"role": "user", "content": "Return a topic object"}]
    assert "prompt" not in captured["payload"]
    assert captured["payload"]["response_format"] == {"type": "json_object"}
    assert captured["payload"]["max_tokens"] == 4096
    assert captured["payload"]["temperature"] == 0.2


def test_cloudflare_structured_output_accepts_markdown_fenced_json(monkeypatch) -> None:
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return b'{"success":true,"result":{"response":"Here is the result:\\n```json\\n{\\\"overview\\\":\\\"A brief idea\\\"}\\n```"}}'

    monkeypatch.setattr("app.llm.cloudflare.urlopen", lambda request, timeout: Response())
    provider = CloudflareWorkersAIProvider(account_id="account", api_token="token", model="@cf/meta/llama-3.1-8b-instruct")

    assert provider.generate_structured("Return an object", task="research_synthesis") == {"overview": "A brief idea"}


def test_cloudflare_retries_malformed_structured_output_once(monkeypatch) -> None:
    import json

    class Response:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return self.body

    responses = [
        Response(b'{"success":true,"result":{"response":"{\\"overview\\": \\"cut off"}}'),
        Response(b'{"success":true,"result":{"response":"{\\"overview\\":\\"complete\\"}"}}'),
    ]
    request_payloads = []

    def fake_urlopen(request, timeout):
        request_payloads.append(json.loads(request.data))
        return responses.pop(0)

    monkeypatch.setattr("app.llm.cloudflare.urlopen", fake_urlopen)
    provider = CloudflareWorkersAIProvider(account_id="account", api_token="token", model="@cf/meta/llama-3.1-8b-instruct")

    assert provider.generate_structured("Return an object", task="research_synthesis") == {"overview": "complete"}
    assert len(request_payloads) == 2
    assert "previous response was not valid JSON" in request_payloads[1]["messages"][0]["content"]


def test_cloudflare_provider_rejects_unsuccessful_response(monkeypatch) -> None:
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return b'{"success":false,"errors":[{"message":"invalid token"}]}'

    monkeypatch.setattr("app.llm.cloudflare.urlopen", lambda request, timeout: Response())
    provider = CloudflareWorkersAIProvider(account_id="account", api_token="token", model="@cf/meta/llama-3.1-8b-instruct")

    with pytest.raises(ProviderUnavailableError, match="invalid token"):
        provider.generate("Tell me something", task="test")


class FakeProvider:
    def __init__(self, name, result=None, error=None, configured=True):
        self.name, self.result, self.error, self.configured, self.calls = name, result, error, configured, 0

    @property
    def is_configured(self): return self.configured

    def generate_structured(self, prompt, *, task):
        self.calls += 1
        if self.error: raise self.error
        return self.result


def connected_repository():
    repository = make_store()
    return repository


def test_router_falls_back_and_records_rate_limit():
    repository = connected_repository()
    first = FakeProvider("openrouter", error=RateLimitError())
    second = FakeProvider("mistral", result={"topics": []})
    router = LLMRouter({"openrouter": first, "mistral": second}, ("openrouter", "mistral"), ProviderHealthRepository(repository))

    assert router.generate_structured("prompt", task="topic_generation") == {"topics": []}
    assert first.calls == 1 and second.calls == 1
    assert repository.hgetall("provider:health:openrouter")["status"] == "rate_limited"

    router.generate_structured("prompt", task="topic_generation")
    assert first.calls == 1  # cooldown avoids another request
    assert second.calls == 2


def test_router_skips_unconfigured_provider():
    repository = connected_repository()
    disabled = FakeProvider("openrouter", configured=False)
    available = FakeProvider("mistral", result={"ok": True})
    router = LLMRouter({"openrouter": disabled, "mistral": available}, ("openrouter", "mistral"), ProviderHealthRepository(repository))

    assert router.generate_structured("prompt", task="topic_generation") == {"ok": True}
    assert disabled.calls == 0
