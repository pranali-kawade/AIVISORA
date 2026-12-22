"""Collect model answers through the direct API or the AeroLink gateway."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from collectors.base import BaseCollector
from config import Settings, load_settings
from schemas.models import AIResponse, PromptItem, SourceType
from utils.normalization import normalize_answer_text, normalize_citations

# Centralized endpoint + API version: defined once here rather than
# scattered through the collector. Overridable per-instance via the
# constructor for testing.
ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_API_VERSION = "2023-06-01"

# Anthropic's Messages API requires an explicit max_tokens -- a plain
# benchmark answer does not need a long completion, and this keeps the
# (billed) request small and predictable.
_DEFAULT_MAX_TOKENS = 1024

_MISSING_KEY_MESSAGE = (
    "ANTHROPIC_API_KEY is not configured; the Anthropic collector cannot make "
    "a live request. Set ANTHROPIC_API_KEY in the environment or .env to "
    "enable it."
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


class AnthropicCollector(BaseCollector):
    """Collects a single answer from the real Anthropic API for one prompt.

    Always returns a validated :class:`AIResponse` -- ``success=True`` with a
    normalized answer on success, or ``success=False`` with an
    ``error_message`` on any failure (missing key, network failure, timeout,
    HTTP error, malformed JSON, missing/empty content). It never raises for
    those expected failure modes and never turns a failure into a
    successful empty response.
    """

    source_type: SourceType = SourceType.LIVE_ANTHROPIC

    def __init__(
        self,
        settings: Optional[Settings] = None,
        api_url: Optional[str] = None,
    ) -> None:
        # Snapshot configuration once per instance (not per call) so tests
        # can inject settings / mutate the environment and build a fresh
        # collector.
        self._settings: Settings = settings if settings is not None else load_settings()
        via_aerolink = self._settings.aerolink_anthropic_configured
        self._api_key = self._settings.aerolink_api_key if via_aerolink else self._settings.anthropic_api_key
        self._api_url = api_url or (
            "https://capi.aerolink.lat/v1/messages" if via_aerolink else ANTHROPIC_MESSAGES_URL
        )
        if via_aerolink:
            self.source_type = SourceType.AEROLINK_ANTHROPIC

    # -- Public API --------------------------------------------------------

    @property
    def model_name(self) -> str:
        """The configured Anthropic model id (never a secret)."""
        if self.source_type == SourceType.AEROLINK_ANTHROPIC:
            return self._settings.aerolink_anthropic_model or self._settings.anthropic_model
        return self._settings.anthropic_model

    def collect(self, prompt: PromptItem) -> AIResponse:
        # 1. No API key -> no network, structured failure.
        if not self._api_key:
            return self._failure(prompt, _MISSING_KEY_MESSAGE)

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_API_VERSION,
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model_name,
            "max_tokens": _DEFAULT_MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt.prompt}],
        }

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
                f"Anthropic HTTP {status}: {self._scrub(self._shorten(body))}",
            )

        # 4. Parse JSON body.
        try:
            data = json.loads(body)
        except (ValueError, TypeError) as exc:
            return self._failure(
                prompt,
                "Anthropic returned a malformed JSON body: " + self._describe_error(exc),
            )

        # 5. Provider-signalled error object (Anthropic uses {"type": "error", "error": {...}}).
        if isinstance(data, dict) and (data.get("type") == "error" or data.get("error")):
            return self._failure(
                prompt,
                "Anthropic returned an error: "
                + self._scrub(self._shorten(json.dumps(data.get("error") or data))),
            )

        # 6. Extract answer + any genuine citation data.
        try:
            answer_raw = self._extract_answer_text(data)
            raw_citations = self._extract_raw_citations(data)
        except Exception as exc:  # noqa: BLE001
            return self._failure(
                prompt,
                "Anthropic response could not be parsed: " + self._describe_error(exc),
            )

        # 7. Normalize (shared normalization layer).
        answer = normalize_answer_text(answer_raw)
        if not answer:
            stop_reason = data.get("stop_reason")
            detail = f" Stop reason: {stop_reason}." if stop_reason else ""
            return self._failure(
                prompt,
                "Anthropic returned an empty or content-free response." + detail,
            )

        # `normalize_citations` returns None ("unavailable") when the
        # response carried no citation structure at all; AIResponse.citations
        # can only hold a list, so that collapses to an empty list here.
        citations = normalize_citations(raw_citations) or []

        # 8. Return the existing schema. Original prompt preserved verbatim.
        return AIResponse(
            source_type=self.source_type,
            model_name=self.model_name,
            prompt_id=prompt.prompt_id,
            prompt=prompt.prompt,
            answer=answer,
            citations=citations,
            citations_known=raw_citations is not None,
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
    def _extract_answer_text(data: Any) -> Optional[str]:
        """Pull the assistant message text out of an Anthropic Messages
        response: ``content`` is a list of typed blocks; only ``text``
        blocks contribute. Returns ``None`` when no usable text is present
        (which the caller treats as a failure, not a successful empty
        answer).
        """
        if not isinstance(data, dict):
            return None
        content = data.get("content")
        if not isinstance(content, list) or not content:
            return None
        parts = [
            block.get("text")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        ]
        return "".join(parts) if parts else None

    @staticmethod
    def _extract_raw_citations(data: Any) -> Optional[list[dict[str, Optional[str]]]]:
        """Extract raw citation dicts from an Anthropic response, only when
        genuine citation data is actually present (Anthropic attaches a
        ``citations`` array to a text block only when citations are
        enabled and a document/web-search source was used -- absent for a
        plain text-only request, never fabricated here).

        Returns:
        - ``None`` when no content block carries citation data at all
          ("unavailable");
        - a list of ``{"url", "title", "domain"}`` dicts (possibly empty)
          when citation data was present. Entries with no usable url/title
          are skipped here and by the normalization layer.
        """
        if not isinstance(data, dict):
            return None
        content = data.get("content")
        if not isinstance(content, list):
            return None

        found_structure = False
        raw: list[dict[str, Optional[str]]] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            citations = block.get("citations")
            if not isinstance(citations, list):
                continue
            found_structure = True
            for cite in citations:
                if not isinstance(cite, dict):
                    continue
                url = cite.get("url")
                title = cite.get("title") or cite.get("document_title")
                if not url and not title:
                    continue
                raw.append(
                    {
                        "url": url if isinstance(url, str) else None,
                        "title": title if isinstance(title, str) else None,
                        "domain": None,
                    }
                )

        if not found_structure:
            return None
        return raw

    # -- Failure handling ---------------------------------------------------

    def _failure(self, prompt: PromptItem, message: str) -> AIResponse:
        return AIResponse(
            source_type=self.source_type,
            model_name=self.model_name,
            prompt_id=prompt.prompt_id,
            prompt=prompt.prompt,
            answer=None,
            citations=[],
            success=False,
            error_message=self._scrub(message) or "Anthropic collection failed.",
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
