"""Firecrawl web-acquisition adapter (Phase 0, replaces crawler/tavily.py).

One job: acquire website page content through the Firecrawl Crawl API and
return it in the same small project-owned result Tavily used, so
``crawler/parser.py`` needs no changes at all (it already duck-types
against the ``AcquiredPage.url`` / ``.content`` fields). No HTML parsing,
schema detection, scoring, or LLM calls happen here.

Firecrawl's crawl endpoint (docs.firecrawl.dev) is asynchronous:

* POST https://api.firecrawl.dev/v2/crawl starts a job and returns
  ``{"success": true, "id": "<job-id>"}``.
* GET https://api.firecrawl.dev/v2/crawl/{id} reports job status; once
  ``status == "completed"`` it carries a ``data`` array of
  ``{"markdown": ..., "metadata": {"sourceURL": ...}}`` page objects.

Because of that, acquiring a site is "start job, then poll the same job
until it finishes" rather than Tavily's single synchronous POST. The poll
loop below is bounded (``max_wait``) and fixed-interval -- it is waiting on
one job to finish, not retrying a failed request, so it does not violate
the project's "one request, no retry" rule for provider calls: the crawl
is started exactly once; failure of the start request or of a poll request
is never retried.

Auth: ``Authorization: Bearer <FIRECRAWL_API_KEY>`` header only (the key is
never put in the URL, query string, or request body).

Uses only the standard library (``urllib`` + ``json`` + ``time``); no new
dependency.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlparse

from config import Settings, load_settings

_log = logging.getLogger(__name__)

FIRECRAWL_CRAWL_URL = "https://api.firecrawl.dev/v2/crawl"
FIRECRAWL_CRAWL_STATUS_URL = "https://api.firecrawl.dev/v2/crawl/{job_id}"
FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"

# Conservative defaults -- safe for the Firecrawl free allocation.
DEFAULT_LIMIT = 5
DEFAULT_TIMEOUT = 60.0
DEFAULT_POLL_INTERVAL = 5.0
DEFAULT_MAX_WAIT = 90.0

_FIRECRAWL_TOKEN = re.compile(r"fc-[A-Za-z0-9_\-]+")


@dataclass(frozen=True)
class AcquiredPage:
    """A single acquired page: its URL and raw extracted content."""

    url: str
    content: Optional[str]


@dataclass(frozen=True)
class WebAcquisitionError:
    """Structured acquisition failure. Never carries a secret.

    ``error_type`` is one of: ``missing_api_key``, ``invalid_url``,
    ``timeout``, ``network_error``, ``http_error`` (any non-2xx --
    ``status_code`` carries the specifics), ``malformed_response``.
    """

    error_type: str
    message: str
    status_code: Optional[int] = None


@dataclass(frozen=True)
class WebAcquisitionResult:
    """What the rest of AEO Radar consumes -- no raw Firecrawl payload leaks."""

    ok: bool
    start_url: str
    pages: tuple[AcquiredPage, ...]
    error: Optional[WebAcquisitionError]


def _perform_request(
    url: str,
    payload: Optional[dict[str, Any]],
    headers: dict[str, str],
    timeout: float,
    method: str = "POST",
) -> tuple[int, str]:
    """One request -> ``(status_code, body_text)``. Non-2xx is returned, not
    raised; transport errors (timeout, connection) propagate to the caller.
    This is the seam manual verification replaces so no real request is made.
    """
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            return int(getattr(response, "status", 200) or 200), body
    except urllib.error.HTTPError as http_error:
        try:
            body = http_error.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - error body is best-effort only
            body = ""
        return int(http_error.code), body


class FirecrawlWebAcquirer:
    """Acquires website pages through the Firecrawl Crawl API.

    Always returns a :class:`WebAcquisitionResult`; expected failures come
    back as ``ok=False`` with a structured :class:`WebAcquisitionError`
    rather than raising. The API key is read only from configuration and is
    never placed in a returned object or an error message.
    """

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        limit: int = DEFAULT_LIMIT,
        timeout: float = DEFAULT_TIMEOUT,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        max_wait: float = DEFAULT_MAX_WAIT,
    ) -> None:
        self._settings = settings if settings is not None else load_settings()
        self._limit = _clamp(limit, 1, 1000)
        self._timeout = float(_clamp(timeout, 10, 150))
        self._poll_interval = max(1.0, float(poll_interval))
        self._max_wait = max(self._poll_interval, float(max_wait))

    def crawl(self, start_url: str) -> WebAcquisitionResult:
        key = self._settings.firecrawl_api_key
        if not key:
            return _fail(start_url, "missing_api_key", "FIRECRAWL_API_KEY is not configured.")

        url = _valid_url(start_url)
        if url is None:
            return _fail(start_url, "invalid_url", f"not a valid http(s) URL: {start_url!r}")

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

        # 1. Start the crawl job. Exactly one request, no retry.
        payload = {
            "url": url,
            "limit": self._limit,
            "maxConcurrency": 2,
            "scrapeOptions": {"formats": ["markdown"]},
        }
        try:
            status, body = _perform_request(FIRECRAWL_CRAWL_URL, payload, headers, self._timeout)
        except Exception as exc:  # noqa: BLE001 - translate every transport failure
            return _fail(url, *_transport_failure(exc, key))

        if not 200 <= status < 300:
            return _fail(url, "http_error", f"Firecrawl HTTP {status}: {_scrub(_error_text(body), key)}", status)

        try:
            data = json.loads(body)
        except ValueError:
            return _fail(url, "malformed_response", "Firecrawl returned a non-JSON body.", status)

        job_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(data, dict) or not data.get("success") or not isinstance(job_id, str) or not job_id:
            return _fail(url, "malformed_response", "Firecrawl did not return a crawl job id.", status)

        # 2. Poll that same job until it finishes -- fixed interval, bounded
        #    by max_wait. This is waiting on one async job, not a retry.
        status_url = FIRECRAWL_CRAWL_STATUS_URL.format(job_id=job_id)
        deadline = time.monotonic() + self._max_wait
        while True:
            try:
                poll_status, poll_body = _perform_request(status_url, None, headers, self._timeout, method="GET")
            except Exception as exc:  # noqa: BLE001
                return _fail(url, *_transport_failure(exc, key))

            if not 200 <= poll_status < 300:
                return _fail(
                    url, "http_error", f"Firecrawl HTTP {poll_status}: {_scrub(_error_text(poll_body), key)}", poll_status
                )

            try:
                poll_data = json.loads(poll_body)
            except ValueError:
                return _fail(url, "malformed_response", "Firecrawl returned a non-JSON status body.", poll_status)

            job_status = poll_data.get("status") if isinstance(poll_data, dict) else None

            if job_status == "completed":
                results = poll_data.get("data")
                if not isinstance(results, list):
                    return _fail(url, "malformed_response", "Firecrawl crawl completed with no 'data' array.", poll_status)
                pages = tuple(
                    AcquiredPage(url=_page_url(item, url), content=_content(item))
                    for item in results
                    if isinstance(item, dict)
                )
                return WebAcquisitionResult(ok=True, start_url=url, pages=pages, error=None)

            if job_status == "failed":
                return _fail(url, "http_error", "Firecrawl crawl job failed.", poll_status)

            if time.monotonic() >= deadline:
                return _fail(url, "timeout", f"Firecrawl crawl job did not complete within {self._max_wait:.0f}s.")

            time.sleep(self._poll_interval)

    def scrape(self, url: str) -> AcquiredPage:
        """Fetch exactly one page via Firecrawl's synchronous single-page
        ``/v2/scrape`` endpoint (Phase 4 -- bounded-agent follow-up
        fetches). Cheaper than starting a full ``/crawl`` job for one URL:
        one request, no retry, no polling. On any failure (missing key,
        invalid URL, transport error, non-2xx, malformed response) returns
        ``AcquiredPage(url=url, content=None)`` -- never raises, never
        fabricates content. The failure reason is logged (secret-free), the
        same discipline :meth:`crawl` uses.
        """
        key = self._settings.firecrawl_api_key
        if not key:
            _log.warning("Firecrawl scrape skipped for %s: FIRECRAWL_API_KEY is not configured.", url)
            return AcquiredPage(url=url, content=None)

        valid = _valid_url(url)
        if valid is None:
            _log.warning("Firecrawl scrape skipped: not a valid http(s) URL: %r", url)
            return AcquiredPage(url=url, content=None)

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        payload = {"url": valid, "formats": ["markdown"]}
        try:
            status, body = _perform_request(FIRECRAWL_SCRAPE_URL, payload, headers, self._timeout)
        except Exception as exc:  # noqa: BLE001 - translate every transport failure
            kind, message = _transport_failure(exc, key)
            _log.warning("Firecrawl scrape %s for %s: %s", kind, url, message)
            return AcquiredPage(url=url, content=None)

        if not 200 <= status < 300:
            _log.warning("Firecrawl scrape HTTP %d for %s: %s", status, url, _scrub(_error_text(body), key))
            return AcquiredPage(url=url, content=None)

        try:
            data = json.loads(body)
        except ValueError:
            _log.warning("Firecrawl scrape returned a non-JSON body for %s", url)
            return AcquiredPage(url=url, content=None)

        item = data.get("data") if isinstance(data, dict) else None
        if not isinstance(item, dict):
            _log.warning("Firecrawl scrape response for %s had no 'data' object.", url)
            return AcquiredPage(url=url, content=None)

        return AcquiredPage(url=_page_url(item, valid), content=_content(item))


def _transport_failure(exc: Exception, key: Optional[str]) -> tuple[str, str]:
    reason = getattr(exc, "reason", exc)
    kind = "timeout" if isinstance(reason, TimeoutError) or "timed out" in str(exc).lower() else "network_error"
    return kind, _scrub(f"{type(exc).__name__}: {exc}", key)


def _fail(start_url: str, error_type: str, message: str, status: Optional[int] = None) -> WebAcquisitionResult:
    return WebAcquisitionResult(
        ok=False,
        start_url=start_url,
        pages=(),
        error=WebAcquisitionError(error_type=error_type, message=message, status_code=status),
    )


def _scrub(text: str, key: Optional[str]) -> str:
    if key:
        text = text.replace(key, "***REDACTED***")
    return _FIRECRAWL_TOKEN.sub("***REDACTED***", text)


def _clamp(value: Any, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return low


def _valid_url(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip()
    parsed = urlparse(candidate)
    return candidate if parsed.scheme in ("http", "https") and parsed.netloc else None


def _error_text(body: str) -> str:
    text = (body or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("error"), str):
            return data["error"][:200]
    except ValueError:
        pass
    return text[:200] or "no response body"


def _page_url(item: dict[str, Any], fallback: str) -> str:
    metadata = item.get("metadata")
    if isinstance(metadata, dict):
        source = metadata.get("sourceURL")
        if isinstance(source, str) and source:
            return source
    return fallback


def _content(item: dict[str, Any]) -> Optional[str]:
    markdown = item.get("markdown")
    if isinstance(markdown, str) and markdown.strip():
        return markdown.strip()
    html = item.get("html")
    if isinstance(html, str) and html.strip():
        return html.strip()
    return None
