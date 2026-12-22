"""Find first-party documentation for a specific audit question."""

import json
import re
from urllib.parse import urlsplit

from crawler.firecrawl import AcquiredPage, _perform_request
from crawler.parser import parse_page
from crawler.public_fetch import public_destination
from config import load_settings

_SEARCH_URL = "https://api.firecrawl.dev/v2/search"
_STOP_WORDS = set(
    "which what where could would should about compare several briefly need "
    "needs needing looking best tools team teams support documentation free"
    .split()
)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text.casefold())) - _STOP_WORDS


def find_help_document(site: str, question: str, *, search_terms: str | None = None, subject: str | None = None):
    key = load_settings().firecrawl_api_key
    if not key:
        return None

    try:
        public_destination(site)
        domain = (urlsplit(site).hostname or "").removeprefix("www.")
        question_text = " ".join(re.findall(r"\w+", question))[:280]
        query = (
            f"site:{domain} {search_terms}"
            if search_terms
            else f"site:{domain} (inurl:help OR inurl:support OR inurl:docs OR inurl:kb) {question_text}"
        )
        status, body = _perform_request(
            _SEARCH_URL,
            {
                "query": query,
                "limit": 2,
                "sources": [{"type": "web"}],
                "scrapeOptions": {"formats": ["markdown"], "onlyMainContent": True},
            },
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            25,
        )
        if status != 200:
            return None
        results = json.loads(body)["data"]["web"]
    except (OSError, ValueError, KeyError, TypeError):
        return None

    matches = []
    wanted = _terms(question)
    for result in results if isinstance(results, list) else []:
        if not isinstance(result, dict):
            continue
        metadata = result.get("metadata") or {}
        source_url = metadata.get("sourceURL") if isinstance(metadata, dict) else None
        url = source_url or result.get("url")
        markdown = result.get("markdown")
        if not isinstance(url, str) or not isinstance(markdown, str) or not markdown.strip():
            continue
        try:
            parsed = urlsplit(url)
            host = parsed.hostname or ""
            if host != domain and not host.endswith(f".{domain}"):
                continue
            if parsed.path in ("", "/"):
                continue
            public_destination(url)
        except (OSError, ValueError):
            continue
        page = parse_page(AcquiredPage(url, markdown))
        title = result.get("title")
        headings = " ".join([title if isinstance(title, str) else "", *page.headings.h1, *page.headings.h2, *page.headings.h3])
        if subject and subject.casefold() not in headings.casefold():
            continue
        heading_terms = _terms(headings)
        heading_hits = len(wanted & heading_terms)
        body_hits = len(wanted & _terms(markdown[:16000]))
        if page.content_present and heading_hits and body_hits >= min(2, len(wanted)):
            is_help = bool(re.search(r"(^|[./-])(help|support|docs|kb|learn)([./-]|$)", host + parsed.path))
            if is_help:
                matches.append(((heading_hits, body_hits), AcquiredPage(url, markdown)))

    return max(matches, key=lambda match: match[0])[1] if matches else None



def find_help_page(site: str, question: str):
    document = find_help_document(site, question)
    return parse_page(document) if document else None
