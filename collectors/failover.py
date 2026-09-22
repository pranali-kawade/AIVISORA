"""Shared LLM-content failover helper (Phase 3).

The single call site every LLM-driven content feature (prompt generation,
query fan-out, gap reasoning, action planning) goes through. It tries
Gemini, then OpenRouter, then Groq -- exactly one request per provider, no
retries within a provider, moving to the next provider only on failure --
and returns a clean failure when all three fail.

This introduces no new HTTP/provider code: it simply reuses the existing
`GeminiCollector` / `OpenRouterCollector` / `GroqCollector` classes (each
already does "one request, no retry" with structured, non-raising failure
handling) by wrapping the content-generation prompt in a `PromptItem` and
calling `.collect()`. No new response schema, no new network layer.

`generate_structured` layers minimal JSON-parsing + Pydantic validation on
top, since every call site needs "ask the LLM for JSON, validate it before
trusting it" (CLAUDE.md section 6). Never fabricates data: a parsing or
validation failure is reported as an error string, never silently coerced.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional, TypeVar

from pydantic import BaseModel, ValidationError

from config import Settings, load_settings
from schemas.models import PromptItem

_T = TypeVar("_T", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.MULTILINE)


def _strip_code_fence(text: str) -> str:
    """LLMs frequently wrap JSON in a ```json ... ``` fence despite being
    asked not to. Strip it if present; leave plain JSON untouched.
    """
    return _CODE_FENCE_RE.sub("", text).strip()


def generate_content(prompt_text: str, *, settings: Optional[Settings] = None) -> tuple[Optional[str], Optional[str]]:
    """Try Gemini, then OpenRouter, then Groq for one piece of generated
    text. Returns ``(text, None)`` on the first provider that succeeds, or
    ``(None, combined_error)`` if all three fail or are unconfigured.
    """
    from collectors.gemini import GeminiCollector
    from collectors.groq import GroqCollector
    from collectors.openrouter import OpenRouterCollector

    resolved_settings = settings if settings is not None else load_settings()
    item = PromptItem(prompt_id="content-generation", prompt=prompt_text)

    errors: list[str] = []
    for collector in (
        GeminiCollector(resolved_settings),
        OpenRouterCollector(resolved_settings),
        GroqCollector(resolved_settings),
    ):
        response = collector.collect(item)
        if response.success and response.answer:
            return response.answer, None
        errors.append(f"{type(collector).__name__}: {response.error_message or 'unknown failure'}")

    return None, "all LLM providers failed: " + "; ".join(errors)


def generate_structured(
    prompt_text: str,
    *,
    model: type[_T],
    as_list: bool = False,
    settings: Optional[Settings] = None,
) -> tuple[Optional[Any], Optional[str]]:
    """``generate_content`` followed by JSON parsing + Pydantic validation.

    Returns ``(validated, None)`` on success -- a ``list[model]`` when
    ``as_list`` is True, otherwise a single ``model`` instance. Returns
    ``(None, error_message)`` on any failure: no provider produced text, the
    text was not valid JSON, the JSON was not the expected shape, or an item
    failed Pydantic validation. Never returns partially-validated data.
    """
    text, error = generate_content(prompt_text, settings=settings)
    if text is None:
        return None, error

    cleaned = _strip_code_fence(text)
    try:
        data = json.loads(cleaned)
    except (ValueError, TypeError) as exc:
        return None, f"LLM output was not valid JSON: {exc}"

    try:
        if as_list:
            if not isinstance(data, list):
                return None, "expected a JSON array from the LLM"
            return [model.model_validate(entry) for entry in data], None
        if not isinstance(data, dict):
            return None, "expected a JSON object from the LLM"
        return model.model_validate(data), None
    except ValidationError as exc:
        return None, f"LLM output failed schema validation: {exc}"
