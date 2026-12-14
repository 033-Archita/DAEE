"""The small internal interface used by the rest of the application."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


class LLMError(RuntimeError):
    """Base LLM error."""


class ProviderUnavailableError(LLMError):
    """Temporary network or upstream availability failure."""


class RateLimitError(LLMError):
    """Provider rate limit failure."""


class StructuredOutputError(LLMError):
    """An otherwise successful response was not valid requested JSON."""


def extract_json_object(text: str, *, provider: str) -> dict[str, Any]:
    """Parse one JSON object from model output; tolerate Markdown fences and leading prose.

    Only the outermost (first) object is accepted, so truncated output can never be
    mistaken for a smaller object nested inside it.
    """
    if not isinstance(text, str) or not text.strip():
        raise StructuredOutputError(f"{provider} returned no structured text.")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```\s*$", "", cleaned)
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError as initial_error:
        start = cleaned.find("{")
        if start == -1:
            raise StructuredOutputError(f"{provider} returned no JSON object.") from initial_error
        try:
            result, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except json.JSONDecodeError as error:
            raise StructuredOutputError(f"{provider} returned invalid structured JSON ({error.msg} at {error.pos}/{len(cleaned)} characters).") from error
    if not isinstance(result, dict):
        raise StructuredOutputError(f"{provider} returned a non-object structured response.")
    return result


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    usage: dict[str, int]


class LLMProvider(ABC):
    name: str

    @property
    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def generate(self, prompt: str, *, task: str) -> LLMResponse: ...

    def generate_structured(self, prompt: str, *, task: str) -> dict[str, Any]:
        response = self.generate(f"{prompt}\n\nReturn only a valid JSON object. Do not use Markdown fences.", task=task)
        return extract_json_object(response.text, provider=self.name)
