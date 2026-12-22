"""HTTP API for live and recurring AEO Radar audits."""

from __future__ import annotations

import json
import logging
import os
from collections import deque
from secrets import compare_digest
from time import monotonic
from contextlib import asynccontextmanager
from threading import Event, Lock, Thread
from typing import Literal
from html import escape
from typing import Iterator, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from agents.graph import run_pipeline
from analysis.gaps import GapCategory, GapFinding, GapStatus
from analysis.visibility import compute_fan_out_coverage
from config import settings
from optimizer.content_drafter import draft_optimization_content
from prompts.generator import fan_out_queries
from schemas.models import PromptItem
from api import projects
from crawler.public_fetch import fetch_public_text

@asynccontextmanager
async def lifespan(_app):
    stop = Event()
    worker = Thread(target=_run_scheduler, args=(stop,), daemon=True, name="radar-scheduler")
    worker.start()
    try:
        yield
    finally:
        stop.set()


app = FastAPI(title="AEO Radar API", lifespan=lifespan)

_recent_requests = deque()
_request_lock = Lock()


@app.middleware("http")
async def protect_api(request: Request, call_next):
    if request.method != "OPTIONS":
        token = os.getenv("AEO_RADAR_ACCESS_TOKEN")
        authorization = request.headers.get("Authorization", "")
        if token and not compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            return JSONResponse({"detail": "API authentication required."}, status_code=401)
        costly = request.method == "POST" and (
            request.url.path.startswith(("/audits/", "/optimize/"))
            or request.url.path == "/fan-out"
            or (request.url.path.startswith("/projects/") and request.url.path.endswith("/runs"))
        )
        if costly:
            try:
                limit = max(1, int(os.getenv("AEO_RADAR_REQUESTS_PER_MINUTE", "12")))
            except ValueError:
                limit = 12
            current = monotonic()
            with _request_lock:
                while _recent_requests and _recent_requests[0] <= current - 60:
                    _recent_requests.popleft()
                if len(_recent_requests) >= limit:
                    return JSONResponse(
                        {"detail": "Audit request limit reached. Try again shortly."},
                        status_code=429, headers={"Retry-After": "60"},
                    )
                _recent_requests.append(current)
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuditRequest(BaseModel):
    """The audit inputs the Next.js frontend's form collects, as a request body."""

    model_config = ConfigDict(str_strip_whitespace=True)

    target_brand: str = Field(..., min_length=1, max_length=200)
    category: str = Field(..., min_length=1, max_length=300)
    website: Optional[str] = None
    competitors: list[str] = Field(default_factory=list, max_length=10)
    competitor_sites: dict[str, str] = Field(default_factory=dict, max_length=10)
    prompt_count: int = Field(default=8, ge=1, le=20)
    mode: Literal["model", "search", "evidence"] = "model"
    case_study: Literal["noise"] | None = None
    country: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$")
    use_openai: bool = True
    use_anthropic: bool = True
    use_gemini: bool = True


class QuestionProvenance(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["search_result", "published_question", "brand_documentation", "model_generated", "manual"]
    intent: Literal["discovery", "comparison", "support"] | None = None
    url: HttpUrl | None = None
    origin: str = Field(default="", max_length=400)
    reason: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def validate_source(self):
        if self.kind in {"search_result", "published_question", "brand_documentation"} and (
            not self.url or self.url.username or self.url.password or not self.origin or not self.reason
        ):
            raise ValueError("Evidence-backed questions need a public source URL, original wording, and inclusion reason.")
        return self


class ProjectInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    audit: AuditRequest
    prompts: list[str] = Field(min_length=1, max_length=20)
    question_sources: dict[str, QuestionProvenance] = Field(default_factory=dict, max_length=20)
    weekly: bool = False
    demo: bool = False


class ChangeInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    action: str = Field(min_length=1, max_length=300)
    note: str = Field(min_length=1, max_length=2000)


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
    if req.mode == "evidence":
        if not settings.firecrawl_configured:
            return []
        from collectors.web_evidence import WebEvidenceCollector

        return [WebEvidenceCollector(noise_case=req.case_study == "noise")]

    if req.mode == "search":
        if not settings.openai_api_key:
            return []
        from collectors.openai import OpenAICollector

        return [OpenAICollector(settings=settings, search=True, country=req.country)]

    selected: list = []
    if req.use_openai and settings.openai_configured:
        from collectors.openai import OpenAICollector

        selected.append(OpenAICollector())
    if req.use_anthropic and settings.anthropic_configured:
        from collectors.anthropic import AnthropicCollector

        selected.append(AnthropicCollector())
    if req.use_gemini and settings.gemini_configured:
        from collectors.gemini import GeminiCollector

        selected.append(GeminiCollector())
    return selected


@app.get("/providers")
def providers() -> dict:
    """Which AI providers are configured -- booleans only, never a secret."""
    return {
        "openai_configured": settings.openai_configured,
        "openai_search_configured": bool(settings.openai_api_key),
        "aerolink_openai_configured": settings.aerolink_openai_configured,
        "aerolink_anthropic_configured": settings.aerolink_anthropic_configured,
        "anthropic_configured": settings.anthropic_configured,
        "gemini_configured": settings.gemini_configured,
        "firecrawl_configured": settings.firecrawl_configured,
        "any_ai_provider_configured": (
            settings.openai_configured
            or settings.anthropic_configured
            or settings.gemini_configured
        ),
    }


def _sse(stage: str, payload: dict) -> str:
    return f"event: {stage}\ndata: {json.dumps(jsonable_encoder(payload))}\n\n"


def _pipeline_state(req: AuditRequest) -> dict:
    return {
        "mode": req.mode,
        "case_study": req.case_study,
        "country": req.country,
        "target_brand": req.target_brand,
        "category": req.category,
        "website": req.website or None,
        "competitors": req.competitors,
        "competitor_sites": req.competitor_sites,
        "prompt_count": req.prompt_count,
    }


def _audit_event_stream(state, *, project=None, **options) -> Iterator[str]:
    def finish(status, message=None, result=None):
        if project:
            projects.save_run(project, status, jsonable_encoder(result) if result else None, message)
        return _sse("done", {"status": status, "message": message})

    try:
        for event in run_pipeline(state, collection_progress=True, **options):
            if event["stage"] == "collection_progress":
                yield _sse(event["stage"], event)
                continue
            yield _sse(event["stage"], event)
            state = event["state"]
            if event["stage"] == "generate_prompts" and not state["prompts"]:
                yield finish("failed", "Prompt generation returned no usable prompts. Check provider configuration or try a saved prompt set.")
                return
            if event["stage"] == "collect_ai_responses" and not any(r.success and r.answer and r.answer.strip() for r in state["ai_responses"]):
                errors = sorted({r.error_message for r in state["ai_responses"] if r.error_message})
                detail = " ".join(errors)[:700]
                yield finish("failed", f"No provider returned a usable answer. {detail}".strip())
                return

        metrics = state["visibility_results"]
        coverage_missing = (
            (state.get("website") and not state.get("website_data"))
            or any(not pages for pages in state.get("competitor_data", {}).values())
            or len(state["prompts"]) < state["prompt_count"]
        )
        partial = metrics.usable_responses < metrics.total_responses or coverage_missing
        yield finish("partial" if partial else "completed", result=state)
    except Exception:
        logging.getLogger(__name__).exception("Audit pipeline failed")
        yield finish("failed", "The audit stopped unexpectedly. Check the backend logs.")


@app.post("/audits/stream")
def stream_audit(req: AuditRequest) -> StreamingResponse:
    providers = _selected_providers(req)
    if not providers:
        raise HTTPException(status_code=400, detail="Select at least one configured AI provider.")
    return StreamingResponse(
        _audit_event_stream(_pipeline_state(req), providers=providers),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _require_project(project_id: str):
    project = projects.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project


def _save_project(req: ProjectInput, project_id=None):
    if req.demo:
        raise HTTPException(status_code=422, detail="Sample audits are retired.")
    if any(not prompt.strip() or len(prompt) > 1500 for prompt in req.prompts):
        raise HTTPException(status_code=422, detail="Use prompts between 1 and 1,500 characters.")
    req.prompts = [prompt.strip() for prompt in req.prompts]
    if len({prompt.casefold() for prompt in req.prompts}) != len(req.prompts):
        raise HTTPException(status_code=422, detail="Remove duplicate prompts before saving.")
    if set(req.question_sources) - set(req.prompts):
        raise HTTPException(status_code=422, detail="Question evidence must match the exact saved question.")
    saved_id = projects.save_project(req.model_dump(mode="json"), project_id)
    return _require_project(saved_id)


def _project_audit(project):
    if project["demo"]:
        raise HTTPException(status_code=410, detail="This project contains a retired sample audit.")

    req = AuditRequest.model_validate(project["audit"])
    providers = _selected_providers(req)
    if not providers:
        raise HTTPException(status_code=400, detail="The saved audit has no configured provider for its selected mode.")
    state = _pipeline_state(req)
    state["run_config"] = req.model_dump(mode="json")
    state["question_sources"] = project.get("question_sources", {})
    state["prompts"] = [
        PromptItem(prompt_id=f"P{index:03d}", prompt=prompt)
        for index, prompt in enumerate(project["prompts"], 1)
    ]
    state["prompt_count"] = len(state["prompts"])
    return _audit_event_stream(state, project=project, providers=providers)


def _run_scheduler(stop):
    while not stop.is_set():
        try:
            project = projects.claim_due_project()
            if project:
                try:
                    for _ in _project_audit(project):
                        if stop.is_set():
                            return
                except HTTPException as exc:
                    projects.save_run(project, "failed", message=str(exc.detail))
                continue
        except Exception:
            logging.getLogger(__name__).exception("Scheduled audit failed")
        stop.wait(60)


@app.get("/benchmarks/noise", response_model=ProjectInput)
def noise_benchmark():
    from analysis.noise_case import NOISE_BENCHMARK, SITE

    return ProjectInput(
        name="Noise · Evidence-backed benchmark",
        audit=AuditRequest(target_brand="Noise", category="Budget Bluetooth-calling smartwatches in India",
                           website=SITE, mode="evidence", case_study="noise", country="IN",
                           prompt_count=len(NOISE_BENCHMARK)),
        prompts=list(NOISE_BENCHMARK),
        question_sources={prompt: QuestionProvenance(**source) for prompt, source in NOISE_BENCHMARK.items()},
    )


@app.get("/projects")
def project_list():
    return projects.list_projects()


@app.post("/projects", status_code=201)
def create_project(req: ProjectInput):
    return _save_project(req)


@app.get("/projects/{project_id}")
def project_detail(project_id: str):
    return {"project": _require_project(project_id), **projects.history(project_id)}


@app.put("/projects/{project_id}")
def update_project(project_id: str, req: ProjectInput):
    _require_project(project_id)
    return _save_project(req, project_id)


@app.post("/projects/{project_id}/runs")
def run_project(project_id: str):
    return StreamingResponse(
        _project_audit(_require_project(project_id)), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/projects/{project_id}/changes", status_code=201)
def log_change(project_id: str, req: ChangeInput):
    _require_project(project_id)
    projects.record_change(project_id, req.action, req.note)
    return {"saved": True}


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
    drafted_faq: Optional[str] = Field(default=None, max_length=20000)
    drafted_product: Optional[str] = Field(default=None, max_length=20000)


@app.post("/optimize/preview")
def optimize_preview(req: PreviewRequest) -> dict:
    try:
        before_html = fetch_public_text(req.url)
    except (OSError, ValueError, LookupError) as exc:
        raise HTTPException(status_code=400, detail="Could not fetch a public website for preview.") from exc
    injected = req.drafted_faq or req.drafted_product or ""
    if before_html:
        if "</main>" in before_html:
            after_html = before_html.replace("</main>", injected + "</main>", 1)
        elif "</body>" in before_html:
            after_html = before_html.replace("</body>", injected + "</body>", 1)
        else:
            after_html = before_html + injected
        # base href
        base_tag = f'<base href="{escape(req.url, quote=True)}">'
        before_html = before_html.replace("<head>", "<head>" + base_tag, 1) if "<head>" in before_html else base_tag + before_html
        after_html = after_html.replace("<head>", "<head>" + base_tag, 1) if "<head>" in after_html else base_tag + after_html
    else:
        after_html = ""
    from crawler.firecrawl import AcquiredPage
    from crawler.parser import parse_page

    before_page = parse_page(AcquiredPage(url=req.url, content=before_html))
    after_page = parse_page(AcquiredPage(url=req.url, content=after_html))

    def values(page):
        headings = (*page.headings.h1, *page.headings.h2, *page.headings.h3)
        return (
            "yes" if "FAQPage" in page.schema_types or any("faq" in text.casefold() or "frequently asked" in text.casefold() for text in headings) else "no",
            ", ".join(page.schema_types) or "None detected",
            page.meta_description or "None detected",
        )

    checklist = [
        {"row": label, "before": before, "after": after}
        for label, before, after in zip(("FAQ detected", "Schema types", "Meta description"), values(before_page), values(after_page))
    ]
    return {
        "banner": "Simulated preview. Not your live site and not a prediction of AI visibility. Block position is illustrative.",
        "before_html": before_html,
        "after_html": after_html,
        "checklist": checklist,
    }
