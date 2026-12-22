"""LangGraph nodes.

Orchestration ONLY. Each node calls one existing Phase 2 / 6-9 / optimizer
function and returns its slice of the state. No business logic is
implemented here.

Phase 11 adds ``generate_prompts_node``, ``collect_ai_responses`` and
``acquire_website_evidence``. Their external dependencies (provider
collector objects, a website-acquisition callable) are read from the
LangGraph ``config["configurable"]`` mapping -- injected in tests, defaulted
to the real implementations by ``agents.graph.run_pipeline``. When a
dependency is absent a node simply passes the corresponding state through
unchanged, so the graph is also runnable Phase 10 style with pre-supplied
data.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from agents.state import PipelineState
from analysis.competitors import discover_competitors
from analysis.attribution import analyze_attribution
from analysis.gaps import analyze_gaps, generate_gap_reasoning
from analysis.response_analyzer import analyze_response, mentions_name
from analysis.visibility import compute_visibility
from optimizer.action_planner import plan_actions
from prompts.generator import generate_prompts


def _configurable(config, key, default=None):
    return ((config or {}).get("configurable") or {}).get(key, default)


def collect(state: PipelineState) -> dict:
    """Phase 10: pass through the already-provided AI responses. Real
    provider collection is intentionally not wired here yet.
    """
    return {"ai_responses": list(state.get("ai_responses", []))}


def generate_prompts_node(state: PipelineState, config=None) -> dict:
    if state.get("prompts"):
        return {}
    category = state.get("category")
    if not category:
        return {"prompts": []}
    return {
        "prompts": generate_prompts(
            brand=state["target_brand"],
            category=category,
            competitors=state.get("competitors") or None,
            prompt_count=state.get("prompt_count") or 8,
        )
    }


def collect_ai_responses(state: PipelineState, config=None) -> dict:
    """Run each injected provider collector over the generated prompts and
    append the resulting ``AIResponse`` objects (keeping any already in
    state, e.g. ingested Google AIO observed data). With no provider
    injected, the existing ``ai_responses`` pass through unchanged.
    """
    return {"ai_responses": [*state.get("ai_responses", []), *iter_ai_responses(state, config)]}


def _collect_answer(provider, prompt):
    response = provider.collect(prompt)
    error = (response.error_message or "").casefold()
    if not response.success and (
        any(reason in error for reason in ("timed out", "timeouterror", "empty or content-free response"))
        or re.search(r"\b50[0234]\b|\b529\b|\bUNAVAILABLE\b", error, re.I)
    ):
        return provider.collect(prompt)
    return response


def iter_ai_responses(state: PipelineState, config=None):
    providers = _configurable(config, "providers") or ()
    if not providers:
        return
    # Each provider handles one prompt at a time. Independent providers can
    # make progress while a request to another provider times out.
    with ThreadPoolExecutor(max_workers=min(3, len(providers))) as pool:
        for prompt in state.get("prompts", []):
            pending = [pool.submit(_collect_answer, provider, prompt) for provider in providers]
            for answer in as_completed(pending):
                yield answer.result()


def _lead_question(state: PipelineState):
    branded = set(state.get("branded_prompt_ids", []))
    candidates = []
    for prompt in state.get("prompts", []):
        if prompt.prompt_id in branded:
            continue
        misses = [
            answer for answer in state.get("analyzed_responses", [])
            if answer.prompt_id == prompt.prompt_id and answer.success and answer.answer
            and not any(hit.mentioned and hit.brand_name == state["target_brand"] for hit in answer.brand_mentions)
        ]
        for competitor in state.get("competitors", []):
            mentions = [
                hit for answer in misses for hit in answer.brand_mentions
                if hit.mentioned and hit.brand_name == competitor
            ]
            if mentions:
                candidates.append(((len(mentions), sum(hit.recommended is True for hit in mentions)), prompt))
    return max(candidates, key=lambda candidate: candidate[0])[1] if candidates else None


def _noise_page_evidence(state: PipelineState) -> dict:
    from analysis.noise_case import CALLING_QUESTION
    from urllib.parse import urlsplit
    from crawler.firecrawl import AcquiredPage
    from crawler.parser import parse_page

    for answer in state.get("ai_responses", []):
        if answer.prompt != CALLING_QUESTION or not answer.success:
            continue
        for citation in answer.citations:
            excerpt = citation.excerpt or ""
            normalized = excerpt.casefold()
            url = str(citation.url or "")
            host = urlsplit(url).hostname or ""
            if (host.endswith(".gonoise.com") and "connect" in normalized
                    and "bluetooth" in normalized and "phone" in normalized):
                return {
                    "website_data": (parse_page(AcquiredPage(url, excerpt)),),
                    "verified_edit": {
                        "prompt_id": answer.prompt_id,
                        "url": url,
                        "title": "NoiseFit Buzz · Calling function",
                        "excerpt": excerpt,
                        "placement": "Immediately below the Calling Function heading, before the pairing steps.",
                        "copy": "Why are incoming calls not showing on my NoiseFit Buzz? Incoming calls appear on the watch only while it is connected to your phone via Bluetooth.",
                    },
                }
    return {"website_data": ()}


def acquire_website_evidence(state: PipelineState, config=None) -> dict:
    """Turn the target and competitor website URLs into ``PageEvidence`` via
    the injected ``acquire`` callable (URL -> ``tuple[PageEvidence, ...]``).
    With no callable injected, any existing evidence in state passes
    through. An acquisition failure yields ``()`` -- never fabricated
    evidence.
    """
    if state.get("case_study") == "noise" and state.get("mode") == "evidence":
        return _noise_page_evidence(state)
    acquire = _configurable(config, "acquire")
    if acquire is None:
        return {}
    update: dict = {}
    if state.get("website"):
        pages = tuple(acquire(state["website"]))
        find_help_page = _configurable(config, "find_help_page")
        question = _lead_question(state) if find_help_page else None
        if question:
            page = find_help_page(state["website"], question.prompt)
            if page:
                update["edit_page"] = {"prompt_id": question.prompt_id, "url": page.url}
                pages = (page, *(item for item in pages if item.url != page.url))
        update["website_data"] = pages
    competitor_sites = state.get("competitor_sites") or {}
    if competitor_sites:
        update["competitor_data"] = {brand: acquire(url) for brand, url in competitor_sites.items()}
    return update


def identify_competitors(state: PipelineState) -> dict:
    if state.get("competitors") or state.get("mode") == "demo":
        return {}
    return {
        "competitors": discover_competitors(
            state.get("ai_responses", []), target=state["target_brand"],
            category=state.get("category") or "",
        ),
    }


def analyze_responses(state: PipelineState) -> dict:
    target = state["target_brand"]
    competitors = state.get("competitors", [])
    return {
        "analyzed_responses": [
            analyze_response(response, target_brand=target, competitors=competitors)
            for response in state.get("ai_responses", [])
        ]
    }


def visibility(state: PipelineState) -> dict:
    responses = state.get("analyzed_responses", [])
    target = state["target_brand"]
    competitors = state.get("competitors", [])
    branded = {
        prompt.prompt_id for prompt in state.get("prompts", [])
        if any(mentions_name(prompt.prompt, brand) for brand in (target, *competitors))
    }
    return {
        "visibility_results": compute_visibility(responses, target_brand=target, competitors=competitors),
        "branded_prompt_ids": sorted(branded),
        "prompt_cohorts": {
            label: compute_visibility(
                [response for response in responses if (response.prompt_id in branded) == is_branded],
                target_brand=target, competitors=competitors,
            )
            for label, is_branded in (("discovery", False), ("branded", True))
        },
    }


def diagnose(state: PipelineState) -> dict:
    responses = state.get("analyzed_responses", [])
    target_evidence = state.get("website_data", ())
    competitor_evidence = state.get("competitor_data", {})
    attribution = analyze_attribution(
        responses,
        target_brand=state["target_brand"],
        competitors=state.get("competitors", []),
        target_website=state.get("website"),
        competitor_sites=state.get("competitor_sites"),
    )
    gaps = analyze_gaps(
        responses,
        attribution=attribution,
        target_evidence=target_evidence,
        competitor_evidence=competitor_evidence,
    )
    if state.get("mode") not in {"demo", "evidence"} and target_evidence:
        gaps = generate_gap_reasoning(
            gaps,
            responses=responses,
            attribution=attribution,
            target_evidence=target_evidence,
            competitor_evidence=competitor_evidence,
        )
    return {"attribution_results": attribution, "gap_results": gaps}


def optimize(state: PipelineState) -> dict:
    return {"action_plan": plan_actions(state["gap_results"], enrich=False)}
