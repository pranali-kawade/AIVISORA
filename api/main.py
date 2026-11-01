"""FastAPI backend for AEO Radar (Phase 5).

A thin HTTP/SSE layer over the existing Phase 1 pipeline generator
(``agents.graph.run_pipeline``) and the existing ``analysis`` /
``optimizer`` / ``collectors`` modules -- none of those are rewritten
here. Response bodies reuse the pipeline's own dataclasses / Pydantic
models directly: ``fastapi.encoders.jsonable_encoder`` serializes both
natively, so there is no separate hand-maintained response-schema layer.

Endpoints:

* ``GET /providers``      -- which AI providers are configured (booleans
  only, never a secret value).
* ``POST /audits/stream`` -- runs one audit and streams a
  ``text/event-stream`` (SSE) progress event per pipeline stage, wrapping
  ``run_pipeline``'s generator directly.
* ``POST /fan-out``       -- Phase 3's query fan-out for a single prompt,
  opt-in from the UI. Never invoked automatically as part of
  ``/audits/stream`` -- CLAUDE.md is explicit that fan-out must not
  auto-run for every prompt in every audit (free-tier quota risk).

CORS is opened only for the local Next.js dev server (``localhost:3000``);
this is a local developer tool, not a public API.
"""

from __future__ import annotations

import json
from typing import Iterator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agents.graph import run_pipeline
from analysis.gaps import GapCategory, GapFinding, GapStatus
from analysis.visibility import compute_fan_out_coverage
from config import settings
from optimizer.content_drafter import draft_optimization_content
from prompts.generator import fan_out_queries
from schemas.models import PromptItem

app = FastAPI(title="AEO Radar API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuditRequest(BaseModel):
    """The audit inputs the Next.js frontend's form collects, as a request body."""

    target_brand: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    website: Optional[str] = None
    competitors: list[str] = Field(default_factory=list)
    competitor_sites: dict[str, str] = Field(default_factory=dict)
    prompt_count: int = Field(default=8, ge=1, le=20)
    use_openai: bool = True
    use_anthropic: bool = True
    use_gemini: bool = True
    use_openrouter: bool = True
    use_groq: bool = True


class FanOutRequest(BaseModel):
    prompt_id: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    target_brand: str = Field(..., min_length=1)
    fan_out_count: int = Field(default=5, ge=1, le=10)


class HeadingsInput(BaseModel):
    """Same shape as ``crawler.parser.Headings`` -- accepted directly from
    the frontend's already-serialized ``website_data`` / ``competitor_data``
    (it came from this same backend's own SSE stream in the first place).
    """

    h1: list[str] = Field(default_factory=list)
    h2: list[str] = Field(default_factory=list)
    h3: list[str] = Field(default_factory=list)


class EvidencePageInput(BaseModel):
    """Same shape as ``crawler.parser.PageEvidence`` -- only the fields
    ``optimizer.content_drafter`` actually reads.
    """

    url: str = Field(..., min_length=1)
    title: Optional[str] = None
    meta_description: Optional[str] = None
    headings: HeadingsInput = Field(default_factory=HeadingsInput)
    sections: list[str] = Field(default_factory=list)


class DraftContentRequest(BaseModel):
    """Same shape as ``analysis.gaps.GapFinding`` (minus ``detection_method``,
    which is irrelevant to drafting) plus the evidence pages to ground the
    draft in -- both copied from an already-completed audit's own result.
    """

    category: GapCategory
    status: GapStatus = GapStatus.OBSERVED
    summary: str = Field(..., min_length=1)
    evidence: list[str] = Field(default_factory=list)
    competitor: Optional[str] = None
    pages: list[EvidencePageInput] = Field(default_factory=list)


def _selected_providers(req: AuditRequest) -> list:
    """The real provider collectors for the environments the caller
    selected, constructed lazily.
    """
    selected: list = []
    if req.use_openai:
        from collectors.openai import OpenAICollector

        selected.append(OpenAICollector())
    if req.use_anthropic:
        from collectors.anthropic import AnthropicCollector

        selected.append(AnthropicCollector())
    if req.use_gemini:
        from collectors.gemini import GeminiCollector

        selected.append(GeminiCollector())
    if req.use_openrouter:
        from collectors.openrouter import OpenRouterCollector

        selected.append(OpenRouterCollector())
    if req.use_groq:
        from collectors.groq import GroqCollector

        selected.append(GroqCollector())
    return selected


@app.get("/providers")
def providers() -> dict:
    """Which AI providers are configured -- booleans only, never a secret."""
    return {
        "openai_configured": settings.openai_configured,
        "anthropic_configured": settings.anthropic_configured,
        "gemini_configured": settings.gemini_configured,
        "openrouter_configured": settings.openrouter_configured,
        "groq_configured": settings.groq_configured,
        "firecrawl_configured": settings.firecrawl_configured,
        "any_ai_provider_configured": (
            settings.openai_configured
            or settings.anthropic_configured
            or settings.gemini_configured
            or settings.openrouter_configured
            or settings.groq_configured
        ),
    }


def _audit_event_stream(req: AuditRequest) -> Iterator[str]:
    state = {
        "target_brand": req.target_brand.strip(),
        "category": req.category.strip(),
        "website": (req.website or "").strip() or None,
        "competitors": req.competitors,
        "competitor_sites": req.competitor_sites,
        "prompt_count": req.prompt_count,
    }
    for event in run_pipeline(state, providers=_selected_providers(req)):
        yield f"event: {event['stage']}\ndata: {json.dumps(jsonable_encoder(event))}\n\n"
    yield "event: done\ndata: {}\n\n"


@app.post("/audits/stream")
def stream_audit(req: AuditRequest) -> StreamingResponse:
    """Run one audit, streaming a progress event after each pipeline stage
    (Phase 1's generator, unchanged). A clear 400 -- never a crash, never a
    silently degraded run -- when no provider is configured or selected.
    """
    if not (
        settings.openai_configured
        or settings.anthropic_configured
        or settings.gemini_configured
        or settings.openrouter_configured
        or settings.groq_configured
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "No AI provider is configured. Set at least one of OPENAI_API_KEY, "
                "ANTHROPIC_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY, or GROQ_API_KEY "
                "in your .env file, then restart the server."
            ),
        )
    if not (req.use_openai or req.use_anthropic or req.use_gemini or req.use_openrouter or req.use_groq):
        raise HTTPException(status_code=400, detail="Select at least one AI environment.")
    return StreamingResponse(_audit_event_stream(req), media_type="text/event-stream")


@app.post("/fan-out")
def fan_out(req: FanOutRequest) -> dict:
    """Opt-in query fan-out (Phase 3) for exactly one prompt at a time.
    The caller (the UI) must trigger this explicitly -- it is never part of
    ``/audits/stream``. The result is explicitly labelled simulated /
    estimated, never presented as an observed real decomposition.
    """
    seed = PromptItem(prompt_id=req.prompt_id, prompt=req.prompt)
    sub_queries = fan_out_queries(seed, fan_out_count=req.fan_out_count)
    coverage = compute_fan_out_coverage(sub_queries, target_brand=req.target_brand)
    return {
        "label": "SIMULATED / ESTIMATED fan-out decomposition -- not an observed real query fan-out.",
        "seed_prompt": seed.prompt,
        "sub_queries": jsonable_encoder(sub_queries),
        "fan_out_coverage": jsonable_encoder(coverage),
    }


@app.post("/optimize/draft")
def optimize_draft(req: DraftContentRequest) -> dict:
    """Draft OPTIMIZE content fragments (FAQ pairs / JSON-LD / meta
    description) for one gap finding, grounded only in the evidence pages
    the caller supplies. Opt-in per finding from the UI, same as
    ``/fan-out`` -- never invoked automatically as part of
    ``/audits/stream``.
    """
    finding = GapFinding(
        category=req.category,
        status=req.status,
        summary=req.summary,
        evidence=tuple(req.evidence),
        competitor=req.competitor,
    )
    draft = draft_optimization_content(finding, req.pages)
    return jsonable_encoder(draft)


class PreviewRequest(BaseModel):
    url: str = Field(..., min_length=1)
    drafted_faq: Optional[str] = None
    drafted_product: Optional[str] = None


@app.post("/optimize/preview")
def optimize_preview(req: PreviewRequest) -> dict:
    import urllib.request
    before_html = ""
    try:
        with urllib.request.urlopen(req.url, timeout=10) as resp:
            before_html = resp.read().decode("utf-8", errors="replace")[:200000]
    except Exception:
        before_html = ""
    injected = req.drafted_faq or req.drafted_product or ""
    if before_html:
        if "</main>" in before_html:
            after_html = before_html.replace("</main>", injected + "</main>", 1)
        elif "</body>" in before_html:
            after_html = before_html.replace("</body>", injected + "</body>", 1)
        else:
            after_html = before_html + injected
        # base href
        base_tag = f'<base href="{req.url}">'
        before_html = before_html.replace("<head>", "<head>" + base_tag, 1) if "<head>" in before_html else base_tag + before_html
        after_html = after_html.replace("<head>", "<head>" + base_tag, 1) if "<head>" in after_html else base_tag + after_html
    else:
        after_html = ""
    checklist = [
        {"row": "FAQ present", "before": "no", "after": "yes" if req.drafted_faq else "no"},
        {"row": "Schema types", "before": "before", "after": "after"},
        {"row": "Meta description", "before": "before", "after": "after"},
    ]
    return {
        "banner": "Simulated preview. Not your live site and not a prediction of AI visibility. Block position is illustrative.",
        "before_html": before_html,
        "after_html": after_html,
        "checklist": checklist,
    }
