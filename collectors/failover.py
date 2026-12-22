"""Generate content with the first usable response from OpenAI, Anthropic, or Gemini."""

from __future__ import annotations

import json
import re
from typing import Any, Optional, TypeVar

from pydantic import BaseModel

from config import Settings, load_settings
from schemas.models import PromptItem

_T = TypeVar("_T", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.MULTILINE)


def _strip_code_fence(text: str) -> str:
    """LLMs frequently wrap JSON in a ```json ... ``` fence despite being
    asked not to. Strip it if present; leave plain JSON untouched.
    """
    return _CODE_FENCE_RE.sub("", text).strip()


def _responses(prompt_text: str, settings: Settings):
    from collectors.anthropic import AnthropicCollector
    from collectors.gemini import GeminiCollector
    from collectors.openai import OpenAICollector

    item = PromptItem(prompt_id="content-generation", prompt=prompt_text)
    for configured, collector in (
        (settings.openai_configured, OpenAICollector),
        (settings.anthropic_configured, AnthropicCollector),
        (settings.gemini_configured, GeminiCollector),
    ):
        if configured:
            yield collector.__name__, collector(settings).collect(item)


def generate_content(prompt_text: str, *, settings: Optional[Settings] = None) -> tuple[Optional[str], Optional[str]]:
    """Return the first usable text response from configured providers."""
    errors = []
    for provider, response in _responses(prompt_text, settings or load_settings()):
        if response.success and response.answer and response.answer.strip():
            return response.answer, None
        errors.append(f"{provider}: {response.error_message or 'empty response'}")
    return None, "; ".join(errors) or "No content-generation provider is configured."


def generate_structured(
    prompt_text: str,
    *,
    model: type[_T],
    as_list: bool = False,
    settings: Optional[Settings] = None,
) -> tuple[Optional[Any], Optional[str]]:
    """Try the next configured provider when output fails JSON or schema validation."""
    errors = []
    for provider, response in _responses(prompt_text, settings or load_settings()):
        if not response.success or not response.answer:
            errors.append(f"{provider}: {response.error_message or 'empty response'}")
            continue
        try:
            data = json.loads(_strip_code_fence(response.answer))
            if as_list:
                if not isinstance(data, list) or not data:
                    raise ValueError("expected a nonempty JSON array")
                return [model.model_validate(entry) for entry in data], None
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            return model.model_validate(data), None
        except (ValueError, TypeError):
            errors.append(f"{provider}: output did not match the expected JSON schema")
    return None, "; ".join(errors) or "No content-generation provider is configured."
