"""Collect model answers through the direct API or the AeroLink gateway."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from collectors.base import BaseCollector
from config import Settings, load_settings
from schemas.models import AIResponse, PromptItem, SourceType
from utils.normalization import normalize_citations

# Centralized endpoint: defined once here rather than scattered through the
# collector. Overridable per-instance via the constructor for testing.
OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"

_MISSING_KEY_MESSAGE = (
    "OPENAI_API_KEY is not configured; the OpenAI collector cannot make a "
    "live request. Set OPENAI_API_KEY in the environment or .env to enable it."
)


def _perform_request(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, str]:
    """Make a single POST and return ``(status_code, body_text)``.

    A non-2xx HTTP response is returned as a normal ``(code, body)`` tuple
    (not raised) so the caller can translate it into a structured failure.
    Transport-level problems (DNS, refused connection, timeout, ...) are
    allowed to propagate and are handled by the caller.
    """
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            status = getattr(response, "status", None) or getattr(response, "code", 200) or 200
            return int(status), body
    except urllib.error.HTTPError as http_error:
        try:
            body = http_error.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - error body is best-effort only
            body = ""
        return int(http_error.code), body


class OpenAICollector(BaseCollector):
    """Collects a single answer from the real OpenAI API for one prompt.

    Always returns a validated :class:`AIResponse` -- ``success=True`` with a
    normalized answer on success, or ``success=False`` with an
    ``error_message`` on any failure (missing key, network failure, timeout,
    HTTP error, malformed JSON, missing/empty content). It never raises for
    those expected failure modes and never turns a failure into a
    successful empty response.
    """

    source_type: SourceType = SourceType.LIVE_OPENAI

    def __init__(
        self,
        settings: Optional[Settings] = None,
        api_url: Optional[str] = None,
        *, search: bool = False, country: str | None = None,
    ) -> None:
        # Snapshot configuration once per instance (not per call) so tests
        # can inject settings / mutate the environment and build a fresh
        # collector.
        self._settings: Settings = settings if settings is not None else load_settings()
        self._search = search
        self._country = country
        via_aerolink = self._settings.aerolink_openai_configured and not search
        self._api_key = self._settings.aerolink_api_key if via_aerolink else self._settings.openai_api_key
        self._api_url = api_url or (
            "https://cgapi.aerolink.lat/v1/responses" if via_aerolink else OPENAI_CHAT_COMPLETIONS_URL
        )
        if via_aerolink:
            self.source_type = SourceType.AEROLINK_OPENAI
        elif search:
            self.source_type = SourceType.OPENAI_SEARCH

    # -- Public API --------------------------------------------------------

    @property
    def model_name(self) -> str:
        """The configured OpenAI model id (never a secret)."""
        if self.source_type == SourceType.AEROLINK_OPENAI:
            return self._settings.aerolink_openai_model or self._settings.openai_model
        return self._settings.openai_search_model if self._search else self._settings.openai_model

    def collect(self, prompt: PromptItem) -> AIResponse:
        # 1. No API key -> no network, structured failure.
        if not self._api_key:
            return self._failure(prompt, _MISSING_KEY_MESSAGE)

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model_name,
            "messages": [{"role": "user", "content": prompt.prompt}],
        }

        if self.source_type == SourceType.AEROLINK_OPENAI:
            payload = {
                "model": self.model_name,
                "input": prompt.prompt,
                "max_output_tokens": 2048,
                "reasoning": {"effort": "low"},
            }
        elif self._search:
            payload["web_search_options"] = (
                {"user_location": {"type": "approximate", "approximate": {"country": self._country}}}
                if self._country else {}
            )

        # 2. Exactly one request. No retry loop, no fallback.
        try:
            status, body = _perform_request(
                self._api_url, payload, headers, self._timeout_seconds()
            )
        except Exception as exc:  # noqa: BLE001 - network / timeout / etc.
            return self._failure(prompt, self._describe_error(exc))

        # 3. HTTP-level failure.
        if status < 200 or status >= 300:
            return self._failure(
                prompt,
                f"OpenAI HTTP {status}: {self._scrub(self._shorten(body))}",
            )

        # 4. Parse JSON body.
        try:
            data = json.loads(body)
        except (ValueError, TypeError) as exc:
            return self._failure(
                prompt,
                "OpenAI returned a malformed JSON body: " + self._describe_error(exc),
            )

        # 5. Provider-signalled error object (can arrive with HTTP 200).
        if isinstance(data, dict) and data.get("error"):
            return self._failure(
                prompt,
                "OpenAI returned an error: "
                + self._scrub(self._shorten(json.dumps(data.get("error")))),
            )

        # 6. Extract answer + any genuine citation data.
        try:
            if self.source_type == SourceType.AEROLINK_OPENAI:
                answer_raw, raw_citations = self._extract_response_output(data)
            else:
                answer_raw = self._extract_answer_text(data)
                raw_citations = self._extract_raw_citations(data)
        except Exception as exc:  # noqa: BLE001
            return self._failure(
                prompt,
                "OpenAI response could not be parsed: " + self._describe_error(exc),
            )

        if self.source_type == SourceType.AEROLINK_OPENAI and data.get("status") == "incomplete":
            reason = (data.get("incomplete_details") or {}).get("reason")
            return self._failure(prompt, f"OpenAI returned an incomplete answer ({reason or 'unknown reason'}).")

        # 7. Normalize (shared normalization layer).
        answer = answer_raw
        if not answer or not answer.strip():
            return self._failure(
                prompt,
                "OpenAI returned an empty or content-free response.",
            )

        # `normalize_citations` returns None ("unavailable") when the
        # response carried no citation structure at all; AIResponse.citations
        # can only hold a list, so that collapses to an empty list here.
        citations = normalize_citations(raw_citations) or []

        # 8. Return the existing schema. Original prompt preserved verbatim.
        return AIResponse(
            source_type=self.source_type,
            country=self._country,
            model_name=data.get("model") or self.model_name,
            prompt_id=prompt.prompt_id,
            prompt=prompt.prompt,
            answer=answer,
            citations=citations,
            citations_known=self._search or raw_citations is not None,
            success=True,
        )

    # -- Request construction -------------------------------------------------

    def _timeout_seconds(self) -> int:
        try:
            seconds = int(self._settings.request_timeout)
        except (TypeError, ValueError):
            seconds = 30
        return seconds if seconds > 0 else 30

    # -- Response parsing -------------------------------------------------------

    @staticmethod
    def _extract_response_output(data: Any) -> tuple[str, list[dict[str, Any]] | None]:
        parts = []
        citations = []
        for item in data.get("output", []):
            if item.get("type") != "message":
                continue
            for part in item.get("content", []):
                if part.get("type") != "output_text":
                    continue
                parts.append(part["text"])
                citations.extend(
                    annotation for annotation in part.get("annotations", [])
                    if annotation.get("type") == "url_citation"
                )
        return "\n".join(parts), citations or None

    @staticmethod
    def _extract_answer_text(data: Any) -> Optional[str]:
        """Pull the assistant message text out of an OpenAI chat completion.
        Returns ``None`` when no usable content is present (which the caller
        treats as a failure, not a successful empty answer).
        """
        if not isinstance(data, dict):
            return None
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        first = choices[0]
        if not isinstance(first, dict):
            return None

        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
            # Some responses return content as a list of typed parts.
            if isinstance(content, list):
                parts = [
                    part.get("text")
                    for part in content
                    if isinstance(part, dict) and isinstance(part.get("text"), str)
                ]
                if parts:
                    return "".join(parts)

        # Legacy / text-completion shape.
        text = first.get("text")
        if isinstance(text, str):
            return text
        return None

    @staticmethod
    def _extract_raw_citations(data: Any) -> Optional[list[dict[str, Any]]]:
        """Extract raw citation dicts from an OpenAI response, only when
        genuine citation/URL data is actually present.

        Returns:
        - ``None`` when the response contains no citation structure at all
          ("unavailable" -- never fabricated);
        - a list of ``{"url", "title", "domain"}`` dicts (possibly empty)
          when a citation structure was present. Entries with no usable
          url/title are skipped here and by the normalization layer.
        """
        if not isinstance(data, dict):
            return None

        found_structure = False
        raw: list[dict[str, Any]] = []

        # Shape: choices[0].message.annotations[] with url_citation entries
        # (the Chat Completions annotation shape used for e.g. web-search
        # results; absent for a plain text-only request, never fabricated).
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                annotations = message.get("annotations")
                if isinstance(annotations, list):
                    found_structure = True
                    for annotation in annotations:
                        if not isinstance(annotation, dict):
                            continue
                        cite = annotation.get("url_citation")
                        if not isinstance(cite, dict):
                            cite = annotation if annotation.get("type") == "url_citation" else None
                        if not isinstance(cite, dict):
                            continue
                        url = cite.get("url")
                        title = cite.get("title")
                        if not url and not title:
                            continue
                        raw.append(
                            {
                                "url": url if isinstance(url, str) else None,
                                "title": title if isinstance(title, str) else None,
                                "domain": None,
                                "start_index": cite.get("start_index"),
                                "end_index": cite.get("end_index"),
                            }
                        )

        if not found_structure:
            return None
        return raw

    # -- Failure handling ---------------------------------------------------

    def _failure(self, prompt: PromptItem, message: str) -> AIResponse:
        return AIResponse(
            source_type=self.source_type,
            country=self._country,
            model_name=self.model_name,
            prompt_id=prompt.prompt_id,
            prompt=prompt.prompt,
            answer=None,
            citations=[],
            success=False,
            error_message=self._scrub(message) or "OpenAI collection failed.",
        )

    def _describe_error(self, exc: BaseException) -> str:
        label = type(exc).__name__
        detail = self._scrub(str(exc))
        return f"{label}: {detail}" if detail else label

    def _scrub(self, text: str) -> str:
        """Defensive backstop: never let the API key leak through a message."""
        if not text:
            return ""
        key = self._api_key
        if key and key in text:
            text = text.replace(key, "***REDACTED***")
        return text

    @staticmethod
    def _shorten(text: str, limit: int = 300) -> str:
        text = (text or "").strip()
        return text if len(text) <= limit else text[:limit] + "..."
