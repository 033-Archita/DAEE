"""Google Gemini REST provider."""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.llm.base import LLMProvider, LLMResponse, ProviderUnavailableError, RateLimitError


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, *, api_key: str | None, model: str, timeout_seconds: int = 20) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    @property
    def endpoint(self) -> str:
        return f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"

    def generate(self, prompt: str, *, task: str) -> LLMResponse:
        return self._request(prompt)

    def generate_structured(self, prompt: str, *, task: str) -> dict[str, Any]:
        response = self._request(f"{prompt}\n\nReturn only a valid JSON object.", json_mode=True)
        from app.llm.base import extract_json_object

        return extract_json_object(response.text, provider=self.name)

    def _request(self, prompt: str, *, json_mode: bool = False) -> LLMResponse:
        if not self.is_configured:
            raise ProviderUnavailableError("Gemini is not configured.")

        generation_config: dict[str, object] = {
            "temperature": 0.2 if json_mode else 0.9,
            "maxOutputTokens": 4096,
        }
        if json_mode:
            generation_config["responseMimeType"] = "application/json"
        request_payload: dict[str, object] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": generation_config,
        }

        request = Request(
            self.endpoint,
            data=json.dumps(request_payload).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout_seconds) as response:
                payload = json.loads(response.read().decode())
        except HTTPError as error:
            details = error.read().decode(errors="replace")[:500]
            if error.code == 429:
                raise RateLimitError(f"Gemini rate limited the request ({error.code}).") from error
            if error.code >= 500 or error.code in {408, 409}:
                raise ProviderUnavailableError(f"Gemini is temporarily unavailable ({error.code}).") from error
            raise ProviderUnavailableError(f"Gemini rejected the request ({error.code}).") from error
        except (URLError, TimeoutError) as error:
            raise ProviderUnavailableError("Gemini could not be reached.") from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ProviderUnavailableError("Gemini returned invalid JSON.") from error

        try:
            candidates = payload["candidates"]
            parts = candidates[0]["content"]["parts"]
            text = "".join(str(part.get("text", "")) for part in parts)
        except (KeyError, IndexError, TypeError) as error:
            raise ProviderUnavailableError("Gemini returned an invalid response.") from error
        if not text.strip():
            raise ProviderUnavailableError("Gemini returned no text content.")

        usage = payload.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self._model,
            usage={
                "prompt_tokens": int(usage.get("promptTokenCount", 0)),
                "completion_tokens": int(usage.get("candidatesTokenCount", 0)),
                "total_tokens": int(usage.get("totalTokenCount", 0)),
            },
        )
