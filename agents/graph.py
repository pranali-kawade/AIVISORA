"""Plain-Python pipeline orchestration (Phase 1 -- LangGraph removed).

``run_pipeline`` is a generator: it calls the existing node functions from
``agents.nodes`` in sequence, unchanged, and yields a small progress event
dict -- ``{"stage": <name>, "state": <running state>}`` -- after each stage
completes. Built as a generator now (rather than a plain function returning
a dict) because Phase 5's SSE streaming endpoint needs exactly this shape;
the last event's ``state`` is the complete pipeline result for callers that
just want the final data.

    generate_prompts -> collect_ai_responses -> analyze_responses
        -> visibility -> acquire_website_evidence -> diagnose -> optimize

No routing, retries, loops, parallel branches, persistence, or checkpoints
-- a single sequential pass over the same node functions Phase 10/11 used.
"""

from __future__ import annotations

import logging
from typing import Iterator

from pydantic import BaseModel, Field

from agents import nodes
from agents.state import PipelineState

_UNSET = object()
_log = logging.getLogger(__name__)

# Fallback direct-fetch limits (standard library only; no retries/caching).
_DIRECT_FETCH_TIMEOUT = 15
_DIRECT_FETCH_MAX_BYTES = 2_000_000

# Phase 4 -- bounded-agent website acquisition: at most this many extra
# single-page fetches beyond the initial crawl, capped in Python regardless
# of what the LLM call below returns.
_MAX_BOUNDED_FOLLOWUP_PAGES = 2


class _AdditionalPageChoice(BaseModel):
    """Validation shape for the Phase 4 bounded-agent follow-up request.
    ``urls`` is intentionally unconstrained text at the Pydantic layer --
    the LLM may only choose from internal links already discovered on
    crawled pages, but that check depends on this specific crawl's data and
    so is enforced in Python (:func:`_bounded_followup_urls`), never
    trusted from the model output alone.
    """

    urls: list[str] = Field(default_factory=list)


def _bounded_followup_urls(pages: tuple, *, max_additional: int = _MAX_BOUNDED_FOLLOWUP_PAGES) -> tuple[str, ...]:
    """One LLM call (Phase 4): given a compact summary of the pages already
    crawled, decide up to ``max_additional`` further single-page fetches
    that would fill in evidence categories that look thin (general content,
    product information, FAQ content, structured data). The candidate set
    is restricted to internal links already discovered on crawled pages --
    a URL the LLM invents, or that was already crawled, is dropped here,
    never fetched. On any provider failure, or if there are no candidate
    links, returns ``()`` -- no follow-up fetch is ever forced.
    """
    from collectors.failover import generate_structured

    crawled_urls = {pe.url for pe in pages}
    candidate_links = sorted({link for pe in pages for link in pe.internal_links} - crawled_urls)
    if not candidate_links:
        return ()

    summary_lines = [
        f"- {pe.url}: title={pe.title!r}, headings=[{', '.join([*pe.headings.h1, *pe.headings.h2][:5]) or '(none)'}], "
        f"schema_types={list(pe.schema_types)}, content_present={pe.content_present}"
        for pe in pages
    ]

    prompt = (
        f"You are deciding whether to fetch up to {max_additional} additional pages of an "
        "already-crawled website, to fill in evidence categories that look thin: general content, "
        "product information, FAQ content, and structured data (JSON-LD schema.org markup).\n\n"
        "Already-crawled pages:\n" + "\n".join(summary_lines) + "\n\n"
        "Links already discovered on those pages (you may ONLY choose from this exact list -- "
        "never propose a URL that is not listed here):\n"
        + "\n".join(f"- {link}" for link in candidate_links) + "\n\n"
        f"Choose at most {max_additional} of the listed links that are most likely to fill a thin "
        "evidence category (e.g. a link whose path or text suggests FAQ, product, pricing, or about "
        "content). If none of the crawled pages look thin, or none of the listed links look "
        "relevant, respond with an empty list.\n"
        'Respond with ONLY a JSON object (no prose, no markdown code fence) with exactly one key, '
        '"urls": a JSON array of the chosen URLs, each copied exactly from the list above.'
    )

    result, _error = generate_structured(prompt, model=_AdditionalPageChoice)
    if result is None:
        return ()

    allowed = set(candidate_links)
    chosen: list[str] = []
    for candidate in result.urls:
        if candidate in allowed and candidate not in chosen:
            chosen.append(candidate)
        if len(chosen) >= max_additional:
            break
    return tuple(chosen)


def _default_providers() -> list:
    """The real provider collectors -- constructed lazily so importing this
    module never pulls in a provider SDK, and tests that inject fakes never
    touch them. Each collector is independently a structured no-op when its
    own API key is absent, so listing all of them here is safe even before
    OpenAI/Anthropic keys are configured.
    """
    from collectors.anthropic import AnthropicCollector
    from collectors.gemini import GeminiCollector
    from collectors.openai import OpenAICollector

    return [
        OpenAICollector(),
        AnthropicCollector(),
        GeminiCollector(),
    ]


def _direct_fetch(url: str) -> str | None:
    """Fallback acquisition: a single standard-library HTTP GET of ``url``.
    Returns the response body text, or ``None`` on any failure. No retries,
    no caching, no recursion -- one request only.
    """
    from crawler.public_fetch import fetch_public_text

    try:
        return fetch_public_text(url, timeout=_DIRECT_FETCH_TIMEOUT, max_bytes=_DIRECT_FETCH_MAX_BYTES).strip() or None
    except (OSError, ValueError, LookupError) as exc:
        _log.warning("Direct website fetch failed: %s", type(exc).__name__)
        return None


def _default_acquire(url: str) -> tuple:
    """Website acquisition for the pipeline.

    PRIMARY: Firecrawl Crawl -> every crawled page parsed into PageEvidence
    (Phase 2 -- multi-page evidence, not just the first page). On a
    successful crawl, one bounded-agent LLM call (Phase 4,
    ``_bounded_followup_urls``) may request up to
    ``_MAX_BOUNDED_FOLLOWUP_PAGES`` further single-page ``scrape()`` fetches
    -- capped in Python and restricted to internal links already
    discovered on crawled pages, never an invented URL.
    FALLBACK: when Firecrawl returns no usable pages (failure OR zero
    pages), a single ``urllib`` HTTP GET of the supplied URL, fed through
    the SAME parser. If both routes come up empty the result is ``()`` --
    evidence is never fabricated. Imported lazily. Failure reasons are
    logged (secret-free) so an all-UNAVAILABLE diagnosis is explainable.
    """
    from crawler.firecrawl import AcquiredPage, FirecrawlWebAcquirer
    from crawler.parser import parse_page, parse_result

    from crawler.public_fetch import public_destination

    try:
        public_destination(url)
    except (OSError, ValueError):
        return ()

    acquirer = FirecrawlWebAcquirer()
    result = acquirer.crawl(url)
    if result.ok and result.pages:
        pages = parse_result(result)
        followup_urls = _bounded_followup_urls(pages)
        extra_evidence = []
        for followup_url in followup_urls:
            try:
                public_destination(followup_url)
            except (OSError, ValueError):
                continue
            evidence = parse_page(acquirer.scrape(followup_url))
            if evidence.content_present:
                extra_evidence.append(evidence)
            else:
                _log.warning("bounded-agent follow-up scrape produced no usable evidence for %s", followup_url)
        return pages + tuple(extra_evidence)

    if not result.ok:
        err = result.error
        firecrawl_reason = (
            f"{getattr(err, 'error_type', 'unknown')}"
            f"{f' (HTTP {err.status_code})' if getattr(err, 'status_code', None) else ''}"
            f" -- {getattr(err, 'message', 'no detail')}"
        )
    else:
        firecrawl_reason = "ok but zero pages"
    _log.warning("Firecrawl acquisition unusable for %s: %s; trying direct HTTP GET", url, firecrawl_reason)

    body = _direct_fetch(url)
    if body:
        evidence = parse_page(AcquiredPage(url=url, content=body))
        if evidence.content_present:
            _log.info("direct HTTP GET recovered evidence for %s (%d chars)", url, len(body))
            return (evidence,)
        _log.warning("direct HTTP GET for %s returned content the parser found empty", url)

    _log.warning(
        "website acquisition failed for %s: Firecrawl unusable (%s) AND direct HTTP GET produced no usable evidence",
        url,
        firecrawl_reason,
    )
    return ()


def _ingest_aio(observations) -> list:
    from collectors.google_aio_observed import GoogleAIOObservedAdapter

    adapter = GoogleAIOObservedAdapter()
    batch = adapter.ingest_records(observations) if isinstance(observations, list) else adapter.load_file(observations)
    return list(batch.responses)


def run_pipeline(
    state: PipelineState, *, providers=_UNSET, acquire=_UNSET, aio_observations=None, collection_progress=False
) -> Iterator[dict]:
    """Run the end-to-end pipeline, yielding a progress event after each
    stage: ``{"stage": <name>, "state": <running PipelineState>}``.

    ``providers`` -- list of collector objects (each exposing ``.collect(prompt)``);
    ``acquire`` -- callable ``url -> PageEvidence | None``. Pass either
    explicitly (including ``[]`` / a fake) to override; omit to use the real
    implementations. ``aio_observations`` -- observation records (list) or a
    JSON file path; ingested via the unchanged Google AIO adapter and seeded
    as observed ``ai_responses``. Missing observations are simply absent.
    """
    working: PipelineState = dict(state)  # shallow copy; never mutate the caller's dict
    if aio_observations is not None:
        working["ai_responses"] = list(working.get("ai_responses", [])) + _ingest_aio(aio_observations)

    from crawler.help_search import find_help_page

    config = {
        "configurable": {
            "providers": _default_providers() if providers is _UNSET else providers,
            "acquire": _default_acquire if acquire is _UNSET else acquire,
            "find_help_page": find_help_page if acquire is _UNSET else None,
        }
    }

    working.update(nodes.generate_prompts_node(working, config))
    yield {"stage": "generate_prompts", "state": working}

    if collection_progress:
        responses = list(working.get("ai_responses", []))
        expected = len(config["configurable"]["providers"]) * len(working.get("prompts", []))
        for index, response in enumerate(nodes.iter_ai_responses(working, config), 1):
            responses.append(response)
            yield {"stage": "collection_progress", "collected": index, "expected": expected}
        working["ai_responses"] = responses
    else:
        working.update(nodes.collect_ai_responses(working, config))
    yield {"stage": "collect_ai_responses", "state": working}

    working.update(nodes.identify_competitors(working))
    yield {"stage": "identify_competitors", "state": working}

    working.update(nodes.analyze_responses(working))
    yield {"stage": "analyze_responses", "state": working}

    working.update(nodes.visibility(working))
    yield {"stage": "visibility", "state": working}

    working.update(nodes.acquire_website_evidence(working, config))
    yield {"stage": "acquire_website_evidence", "state": working}

    working.update(nodes.diagnose(working))
    yield {"stage": "diagnose", "state": working}

    working.update(nodes.optimize(working))
    yield {"stage": "optimize", "state": working}
