# AEO Radar — Implementation Handoff

You are working as a senior Python developer on an existing, already-working
codebase (AEO Radar — an AI-search-visibility auditor). The architecture
decisions below have already been made and reviewed. Your job is to
**implement them as specified, not to redesign or improve on them.**

## Mindset

This codebase is deliberately small and plain: Pydantic validation
everywhere, one request per collector call with no retries, no shared
abstraction layers between providers, duck-typed data passed between
modules instead of interfaces. That is the house style on purpose, not an
oversight. Match it exactly. Write the least code that correctly does what
a step below asks — if you notice yourself reaching for a base class, a
factory, a config flag, a retry policy, or a new framework that the
existing code doesn't already use, stop and do the plain version instead.

Before modifying any existing file: read it in full first. Do not guess its
structure, do not reformat it, do not rename existing symbols, do not
"clean up" unrelated code while you're in there.

## Hard rules (from the original project spec — still in force)

1. Inspect a file before modifying it. Never overwrite working code
   unnecessarily. Make small, isolated changes.
2. Type hints everywhere. Clear function/class names.
3. Keep provider-specific code isolated inside `collectors/`. No API calls
   inside UI/route-handler code; no business logic inside UI code.
4. No secrets in source files — environment variables via `.env` only.
5. Every network request has a timeout. Handle connection errors, rate
   limits, and malformed responses without raising to the caller — return a
   structured failure instead (this codebase's existing collectors already
   do this; copy the pattern exactly).
6. Validate all LLM-generated structured output with Pydantic before
   trusting it.
7. Keep deterministic calculations (percentages, ratios, rankings,
   aggregation) in plain Python. Never ask an LLM to compute a number.
8. Do not introduce a dependency unless a phase below explicitly requires
   it.
9. No tests, anywhere, at any point — new or existing. Do not write
   `tests_*.py` scripts, do not use `pytest` or `unittest`, and do not run
   any of the 22 existing `tests_phaseXX_manual.py` files (they get deleted
   in Phase 0, see below). The only check after each phase is running the
   actual script/app once and reading the output yourself — no test file
   involved, nothing left behind, just executing the thing to see it work.
   (Pydantic validation of LLM output and structured responses is not a
   test — that stays exactly as it is everywhere it already exists.)

## Data-honesty constraints (non-negotiable, specific to this project)

- Every AI response gets a `SourceType` reflecting the **actual
  infrastructure that served it** — never the commercial product a model's
  name happens to resemble.
- There is no free API for OpenAI or Anthropic — do not add
  `SourceType.OPENAI_FREE` / `ANTHROPIC_FREE`, and do not label a
  Groq/OpenRouter open-weight response (including anything named
  "gpt-oss") as OpenAI or Anthropic output. It isn't.
- Real ChatGPT / Claude / Perplexity / Google AI Mode coverage is only
  legitimate through the existing manual "observed" pattern
  (`google_aio_observed.py`) — a human records what the real product said,
  tagged as observed/sample data, never as a live API result. Do not build
  anything that implies automated access to these products.
- If a task seems to require faking or relabeling a source, stop and ask
  instead of proceeding.

## Explicit overengineering guardrails

- No new abstraction layers, base classes, or factories unless 3+
  near-identical cases already exist in the codebase to justify one (they
  currently don't — each collector duplicates its own request/response
  handling on purpose; keep doing that for new collectors).
- No new config flags or feature toggles beyond what a phase below asks
  for.
- No retry/backoff logic beyond what's specified — existing collectors are
  deliberately "one request, no retry."
- No new logging framework, custom exception hierarchy, or dependency
  injection.
- No speculative generalization for hypothetical future providers or
  features not listed below.
- Classes only where the existing pattern already uses classes
  (collectors). Plain functions everywhere else (nodes, the pipeline
  runner).
- Do **not** touch `analysis/visibility.py`'s core calculations, and do not
  make prompt count or fan-out count LLM-decided — both stay exactly as
  they are: deterministic Python parameters.

## Starting-point files

Two draft collector files were produced in the design review and need to be
placed and verified against this repo's actual `config.py` / `models.py`
(field names may need adjusting once Phase 0 lands):
- `collectors/groq.py` — new, third LLM provider, OpenAI-compatible chat
  completions, mirrors `openrouter.py`'s structure and safety discipline.
- `crawler/firecrawl.py` — replaces `crawler/tavily.py`, same output shapes
  (`AcquiredPage` / `WebAcquisitionResult` / `WebAcquisitionError`) so
  `crawler/parser.py` needs no changes at all (it already duck-types
  against these fields).

Treat both as drafts to review and adapt, not as final drop-in code.

---

## Phased plan

Run phases continuously — do not stop between phases unless the manual
check after a phase shows something is actually broken (see "Process for
every phase" below for the exact rule).

### Phase 0 — Provider wiring
- Place `collectors/groq.py` and `crawler/firecrawl.py`.
- `schemas/models.py`: add `SourceType.GROQ_FREE`.
- `config.py`: add `groq_api_key`, `groq_model`, `groq_configured`;
  `firecrawl_api_key`, `firecrawl_configured`. Remove `tavily_api_key` and
  the `mock_mode` field entirely (decorative, was never enforced).
- Delete `crawler/tavily.py`.
- Delete all 22 existing `tests_phaseXX_manual.py` files, and any other
  test file in the repo. They are not being replaced or migrated — the
  project is not using tests going forward, full stop.
- API keys move from optional to required-to-run: at least one of
  Gemini/OpenRouter/Groq must be configured, or the app should show a clear
  setup message — not crash, not silently degrade.

### Phase 1 — Remove LangGraph
- Delete the `StateGraph` usage in `agents/graph.py`. Replace
  `run_pipeline()` with a plain Python **generator** function that calls the
  existing node functions from `agents/nodes.py` in sequence, unchanged,
  yielding a small progress event dict after each stage completes (needed
  for Phase 5's SSE streaming — build this as a generator now rather than
  retrofitting later).
- Remove the `langgraph` dependency from `requirements.txt`.
- The acquisition step inside this pipeline should call
  `FirecrawlWebAcquirer.crawl()`, and on total failure fall back to a raw
  `urllib` GET of just the start URL (same as the old Tavily fallback) —
  keep this one, it's a raw fetch, not fabricated content.

### Phase 2 — Thread multi-page evidence through DIAGNOSE
- `agents/state.py`: `website_data` becomes `tuple[PageEvidence, ...]`;
  same for each competitor's evidence.
- `analysis/gaps.py`: every per-category check (`_has_faq_evidence`,
  `_has_product_evidence`, `_evidence_terms`, `_schema_types`, etc.) moves
  from "does this one page have X" to "does *any* crawled page have X",
  and findings should note which page had (or lacked) the evidence where
  that's meaningful.
- `analysis/attribution.py`: take the domain for matching from the crawl's
  root URL, not from a single page's `.url`.
- Manually run the diagnose step against a real (or previously-used) site
  and check the output before moving to Phase 3 — this is the phase most
  likely to silently break something, so actually look at the result.

### Phase 3 — LLM-driven content + provider failover
- Build one small shared helper used by every LLM-content call site: try
  Gemini, then OpenRouter, then Groq; return a clean failure if all three
  fail. No retries within a single provider — that's still "one request, no
  retry" per provider, just try the next provider on failure.
- Delete `prompts/templates.py`. Rewrite `prompts/generator.py`: prompt
  *count* stays a Python parameter; prompt *content* comes from the
  failover helper, validated as `list[PromptItem]` via Pydantic.
- New: query fan-out. Given a seed `PromptItem`, one LLM call (via the same
  failover helper) produces N sub-queries (N is a Python parameter),
  validated the same way. New deterministic `Fan-Out Coverage` ratio in
  `visibility.py` — fraction of sub-queries where the target brand appears.
  Label this feature explicitly as simulated/estimated, never as an
  observed real decomposition.
- `analysis/gaps.py`: gap *reasoning* moves to an LLM call grounded only in
  the evidence `parser.py`/`schema_detector.py` already extracted (never
  asked to guess unobserved content), output validated against the
  existing `GapFinding`/`GapCategory`/`GapStatus` enums so it can't invent
  a category.
- `optimizer/action_planner.py`: action generation moves to an LLM call
  grounded in the `GapReport`, output constrained to existing
  `Priority`/`ImpactLevel` enums. The "no guarantee" disclaimer is appended
  in Python code after the LLM response — never left to the model.
- No deterministic content fallback anywhere in this phase — total
  provider failure returns a clear failed/empty state, not fake content.

### Phase 4 — Bounded-agent website acquisition
- After the initial Firecrawl crawl, one LLM call looks at which evidence
  categories are thin and the internal links already discovered on crawled
  pages, and may request up to 2 additional single-page fetches — capped
  in Python, and the LLM may only choose from URLs already present in the
  crawled data (never an invented URL).
- Add a `scrape(url) -> AcquiredPage` method to `crawler/firecrawl.py`
  (Firecrawl's synchronous single-page `/v2/scrape` endpoint) for this —
  don't spin up another full `/crawl` job for one page.

### Phase 5 — FastAPI backend + Next.js frontend + SSE
- New thin FastAPI layer wrapping the Phase-1 generator pipeline. Reuse the
  existing dataclasses as response models directly (FastAPI serializes
  stdlib dataclasses natively) — do not rewrite `analysis/`, `collectors/`,
  or `optimizer/`.
- One streaming endpoint (`StreamingResponse`, `text/event-stream`) that
  yields the pipeline generator's progress events.
- New Next.js app (TypeScript) with a form for brand/category/competitors,
  an `EventSource`/fetch-stream client for the SSE endpoint, and real
  charts (Recharts or Chart.js) for the TRACK metrics — replacing
  `app.py`'s plain text rows. Generate TS types from FastAPI's OpenAPI
  schema via `openapi-typescript` rather than hand-writing them.
- Visual OPTIMIZE output: rendered FAQ/schema previews and a before/after
  (`PageEvidence` vs. LLM-drafted addition) comparison. Drafted fragments
  (FAQ pairs, JSON-LD, meta descriptions) grounded only in extracted
  evidence, with explicit placeholders for anything unverifiable, labeled
  as drafts needing fact-check — never a full rewritten page.

### Phase 6 — only if explicitly requested later
- Manual "observed" adapters for ChatGPT/Claude/Perplexity, built exactly
  like `google_aio_observed.py`. Do not build this unless asked — it's not
  automatable and wasn't committed to in the design review.

---

## Process for every phase

1. Restate in 3–5 bullets what you're about to change and which files —
   before writing any code. This is for the record, not a checkpoint —
   proceed immediately after stating it, don't wait for a response.
2. Implement only that phase. Do not write test files for any of it.
3. Manually run the affected code and report what you observed (not a
   pass/fail from a test script — an actual description of the output).
4. List files created/modified — including any of the existing
   `tests_phaseXX_manual.py` files you deleted because the code they
   tested no longer exists.
5. If step 3 shows something actually broken (an error, a crash, output
   that doesn't match what the phase should produce), stop immediately and
   report it — do not build a later phase on top of something already
   known to be broken. Otherwise, continue straight into the next phase
   without waiting for confirmation.

When reporting a multi-phase run, deliver the diff as an actual file
(e.g. `git diff > phaseN.patch`, or full current contents of changed
files written to plain text) rather than a pasted compact tool-call
summary — that rendering has come through corrupted when copied into
review conversations.

If anything below isn't covered clearly enough to implement without
guessing, stop and ask rather than inventing a design.