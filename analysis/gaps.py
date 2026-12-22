"""Gap detection (Phase 7 -- DIAGNOSE) plus LLM-grounded reasoning (Phase 3).

``analyze_gaps`` identifies *probable / observed* gaps by comparing
already-acquired data: normalized AI responses (Phase 3A), target and
competitor website ``PageEvidence`` (Phase 5B), the schema detector
(Phase 5B) and the attribution results (``analysis.attribution``). It
remains fully deterministic -- no LLM, no embeddings, no semantic
similarity, no network, no scoring. The same input always produces the
same output, and this function alone is safe to call with zero LLM
providers configured.

Wording is deliberately conservative. A missing deterministic match is a
"probable gap" / "not observed in acquired evidence" -- never proof that a
website lacks information (CLAUDE.md section 6). Findings never claim to
know why a model produced an answer, and never make a causal claim.

Term comparison is exact-token only (lower-cased words of length >= 4,
minus a small stop-word list). There is no stemming or synonym handling, so
it over-reports rather than under-reports -- hence "probable".

``generate_gap_reasoning`` (Phase 3) is a separate, optional enrichment
step with two parts, both grounded ONLY in evidence ``analyze_gaps`` already
had access to -- never asked to guess unobserved content:

1. For each OBSERVED finding, ask the LLM failover helper
   (``collectors.failover``) for a short elaboration of that finding's own
   evidence. The returned category/status are validated to match the
   finding they were generated for -- the LLM cannot invent or reassign a
   category.
2. Ask the LLM, grounded in the same evidence snapshot ``analyze_gaps``
   built its findings from, whether it can identify additional gaps the
   deterministic exact-token-overlap check missed (e.g. a same-concept
   mismatch expressed in different wording). Only ``OBSERVED`` additional
   findings are accepted, category/status are still validated against the
   existing ``GapCategory``/``GapStatus`` enums, and every such finding is
   tagged ``detection_method=DetectionMethod.LLM_GROUNDED`` so it is never
   silently conflated with a deterministic finding (mirrors the
   ``SourceType`` discipline used elsewhere in this codebase).

Both parts make a network call; if every provider fails, part 1 leaves the
finding's summary as-is plus an honest note that elaboration was
unavailable, and part 2 simply yields no additional findings -- never a
fabricated explanation or a fabricated gap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import Enum
from typing import Iterable, Mapping, Optional, Union

from pydantic import BaseModel, Field

from analysis.attribution import AttributionSummary, CitationState
from analysis.visibility import ResponseRecord
from crawler.parser import PageEvidence
from crawler.schema_detector import detect_schema
from schemas.models import AIResponse


class GapCategory(str, Enum):
    CONTENT = "CONTENT_GAP"
    PRODUCT_INFORMATION = "PRODUCT_INFORMATION_GAP"
    FAQ = "FAQ_GAP"
    EVIDENCE = "EVIDENCE_GAP"
    CITATION = "CITATION_GAP"
    STRUCTURED_DATA = "STRUCTURED_DATA_GAP"
    COMPETITOR_CONTENT = "COMPETITOR_CONTENT_GAP"
    CRAWLER_ACCESS = "CRAWLER_ACCESS_GAP"
    ON_PAGE_BASICS = "ON_PAGE_BASICS_GAP"


class GapStatus(str, Enum):
    OBSERVED = "OBSERVED"          # a probable gap was observed from the evidence
    NOT_OBSERVED = "NOT_OBSERVED"  # the deterministic check ran and found no gap
    UNAVAILABLE = "UNAVAILABLE"    # the evidence needed to assess was not available


class DetectionMethod(str, Enum):
    """How a finding was identified -- kept explicit (same discipline as
    ``SourceType``) so a deterministic finding and an LLM-identified one are
    never silently conflated.
    """

    DETERMINISTIC = "deterministic"  # produced by analyze_gaps()'s exact-token-overlap checks
    LLM_GROUNDED = "llm_grounded"    # additional gap identified by generate_gap_reasoning()


@dataclass(frozen=True)
class GapFinding:
    category: GapCategory
    status: GapStatus
    summary: str
    evidence: tuple[str, ...] = ()
    competitor: Optional[str] = None  # set for COMPETITOR_CONTENT_GAP findings
    detection_method: DetectionMethod = DetectionMethod.DETERMINISTIC


@dataclass(frozen=True)
class GapReport:
    target_brand: str
    competitors: tuple[str, ...]
    findings: tuple[GapFinding, ...]


# A small, standard English stop-word list.
_STOPWORDS = frozenset(
    "about above after again against also and any are because been before being between "
    "both but can cannot could did does doing down during each few for from further had "
    "has have having here how into its itself more most not now off once only other our "
    "out over own same should some such than that the their them then there these they "
    "this those through under until very was were what when where which while who whom "
    "why will with would you your".split()
)
_WORD_RE = re.compile(r"[a-z0-9]+")
_MAX_EVIDENCE_TERMS = 12

_PRODUCT_TERMS = frozenset(
    "price pricing product products specification specifications specs feature features "
    "model dimensions weight warranty shipping purchase capacity material".split()
)
_PRODUCT_SCHEMA_TYPES = frozenset({"product", "offer", "aggregaterating", "review"})
_FAQ_SCHEMA_TYPES = frozenset({"faqpage", "question"})
_FAQ_HEADING_TERMS = ("faq", "faqs", "frequently asked", "frequently-asked", "questions")
_COMMON_SCHEMA_TYPES = ("Organization", "Product", "FAQPage", "BreadcrumbList", "WebSite", "WebPage")


def _terms(*texts: Optional[str]) -> frozenset[str]:
    out: set[str] = set()
    for text in texts:
        for word in _WORD_RE.findall((text or "").casefold()):
            if len(word) >= 4 and word not in _STOPWORDS:
                out.add(word)
    return frozenset(out)


def _evidence_terms(pages: Iterable[PageEvidence]) -> frozenset[str]:
    """Terms observed on ANY of the crawled pages (Phase 2: multi-page)."""
    out: set[str] = set()
    for pe in pages:
        h = pe.headings
        out |= _terms(pe.title, pe.meta_description, *h.h1, *h.h2, *h.h3, *pe.sections)
    return frozenset(out)


def _has_evidence(pages: Iterable[PageEvidence]) -> bool:
    return any(pe.content_present for pe in pages)


def _page_schema_types(pe: PageEvidence) -> tuple[str, ...]:
    return tuple(pe.schema_types) if pe.schema_types else detect_schema(pe.json_ld).types


def _schema_types(pages: Iterable[PageEvidence]) -> tuple[str, ...]:
    """Schema types observed across all crawled pages, deduplicated,
    first-seen order preserved.
    """
    seen: list[str] = []
    for pe in pages:
        for t in _page_schema_types(pe):
            if t not in seen:
                seen.append(t)
    return tuple(seen)


def _page_has_faq(pe: PageEvidence) -> bool:
    if detect_schema(pe.json_ld).has_faq:
        return True
    if {t.casefold() for t in _page_schema_types(pe)} & _FAQ_SCHEMA_TYPES:
        return True
    headings = " ".join([*pe.headings.h1, *pe.headings.h2, *pe.headings.h3]).casefold()
    return any(term in headings for term in _FAQ_HEADING_TERMS)


def _faq_page(pages: Iterable[PageEvidence]) -> Optional[PageEvidence]:
    """The first crawled page with FAQ evidence, or None if no page has it."""
    return next((pe for pe in pages if _page_has_faq(pe)), None)


def _has_faq_evidence(pages: Iterable[PageEvidence]) -> bool:
    return _faq_page(pages) is not None


def _page_has_product(pe: PageEvidence) -> bool:
    if {t.casefold() for t in _page_schema_types(pe)} & _PRODUCT_SCHEMA_TYPES:
        return True
    return bool(_evidence_terms([pe]) & _PRODUCT_TERMS)


def _product_page(pages: Iterable[PageEvidence]) -> Optional[PageEvidence]:
    """The first crawled page with product-information evidence, or None."""
    return next((pe for pe in pages if _page_has_product(pe)), None)


def _has_product_evidence(pages: Iterable[PageEvidence]) -> bool:
    return _product_page(pages) is not None


def _sample(terms: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(terms)[:_MAX_EVIDENCE_TERMS])


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def analyze_gaps(
    responses: Iterable[Union[AIResponse, ResponseRecord]],
    *,
    attribution: AttributionSummary,
    target_evidence: tuple[PageEvidence, ...] = (),
    competitor_evidence: Optional[Mapping[str, tuple[PageEvidence, ...]]] = None,
) -> GapReport:
    """Produce one :class:`GapFinding` for each of the seven categories
    (CONTENT, PRODUCT_INFORMATION, FAQ, EVIDENCE, CITATION, STRUCTURED_DATA)
    plus one COMPETITOR_CONTENT finding per competitor, in that fixed order.

    ``target_evidence`` / ``competitor_evidence`` are the tuples of every
    page the crawl acquired (Phase 2: multi-page) -- a category check is
    OBSERVED (a gap) only when NO crawled page has the evidence.

    Pass the *same* ``responses`` sequence that was given to
    :func:`analysis.attribution.analyze_attribution` -- findings are aligned
    with ``attribution.responses`` by position.
    """
    records = [r if isinstance(r, ResponseRecord) else ResponseRecord(r) for r in responses]
    competitor_evidence = dict(competitor_evidence or {})

    tgt_ok = _has_evidence(target_evidence)
    tgt_terms = _evidence_terms(target_evidence)

    all_response_terms: set[str] = set()
    target_response_terms: set[str] = set()
    for record, ratt in zip(records, attribution.responses):
        if not ratt.usable:
            continue
        terms = _terms(record.response.answer)
        all_response_terms |= terms
        if ratt.target_mentioned:
            target_response_terms |= terms

    findings: list[GapFinding] = [
        _content_gap(tgt_ok, tgt_terms, all_response_terms, attribution.usable_responses),
        _product_gap(tgt_ok, target_evidence),
        _faq_gap(tgt_ok, target_evidence),
        _evidence_gap(tgt_ok, tgt_terms, target_response_terms, attribution.target_mention_count),
        _citation_gap(attribution),
        _structured_data_gap(tgt_ok, target_evidence),
    ]
    for brand in attribution.competitors:
        findings.append(_competitor_gap(brand, target_evidence, tgt_ok, tgt_terms, competitor_evidence.get(brand, ())))

    return GapReport(
        target_brand=attribution.target_brand,
        competitors=attribution.competitors,
        findings=tuple(findings),
    )


# ---------------------------------------------------------------------------
# per-category rules
# ---------------------------------------------------------------------------
def _content_gap(tgt_ok, tgt_terms, response_terms, usable_count) -> GapFinding:
    if not tgt_ok:
        return GapFinding(GapCategory.CONTENT, GapStatus.UNAVAILABLE,
                          "Target website evidence was not available for a content comparison.")
    if usable_count == 0:
        return GapFinding(GapCategory.CONTENT, GapStatus.UNAVAILABLE,
                          "No usable AI responses were available for a content comparison.")
    missing = response_terms - tgt_terms
    if missing:
        return GapFinding(GapCategory.CONTENT, GapStatus.OBSERVED,
                          "Terms present in the analyzed AI responses were not observed in the target "
                          "website evidence (probable content gap).", evidence=_sample(missing))
    return GapFinding(GapCategory.CONTENT, GapStatus.NOT_OBSERVED,
                      "All significant terms from the analyzed AI responses were also observed in the "
                      "target website evidence.")


def _product_gap(tgt_ok, target_evidence) -> GapFinding:
    if not tgt_ok:
        return GapFinding(GapCategory.PRODUCT_INFORMATION, GapStatus.UNAVAILABLE,
                          "Target website evidence was not available to check for product information.")
    page = _product_page(target_evidence)
    if page is not None:
        return GapFinding(GapCategory.PRODUCT_INFORMATION, GapStatus.NOT_OBSERVED,
                          "Product-information signals (product structured data or product-related "
                          "terms) were observed in the target website evidence.",
                          evidence=(f"observed on {page.url}",))
    return GapFinding(GapCategory.PRODUCT_INFORMATION, GapStatus.OBSERVED,
                      "Product-information signals were not observed on any of the crawled target "
                      "website pages (probable product-information gap).")


def _faq_gap(tgt_ok, target_evidence) -> GapFinding:
    if not tgt_ok:
        return GapFinding(GapCategory.FAQ, GapStatus.UNAVAILABLE,
                          "Target website evidence was not available to check for FAQ evidence.")
    page = _faq_page(target_evidence)
    if page is not None:
        return GapFinding(GapCategory.FAQ, GapStatus.NOT_OBSERVED,
                          "FAQ evidence was observed in the analyzed website evidence.",
                          evidence=(f"observed on {page.url}",))
    return GapFinding(GapCategory.FAQ, GapStatus.OBSERVED,
                      "FAQ evidence was not observed on any of the crawled website pages.")


def _evidence_gap(tgt_ok, tgt_terms, target_response_terms, target_mention_count) -> GapFinding:
    if not tgt_ok:
        return GapFinding(GapCategory.EVIDENCE, GapStatus.UNAVAILABLE,
                          "Target website evidence was not available to check for supporting evidence.")
    if target_mention_count == 0:
        return GapFinding(GapCategory.EVIDENCE, GapStatus.UNAVAILABLE,
                          "No analyzed AI response mentions the target brand, so a target evidence "
                          "gap could not be assessed.")
    missing = target_response_terms - tgt_terms
    if missing:
        return GapFinding(GapCategory.EVIDENCE, GapStatus.OBSERVED,
                          "AI responses that mention the target contain terms for which corresponding "
                          "supporting evidence was not observed in the target website evidence "
                          "(probable evidence gap).", evidence=_sample(missing))
    return GapFinding(GapCategory.EVIDENCE, GapStatus.NOT_OBSERVED,
                      "For AI responses that mention the target, all significant terms were also "
                      "observed in the target website evidence.")


def _citation_gap(attribution: AttributionSummary) -> GapFinding:
    if not attribution.target_domain:
        return GapFinding(GapCategory.CITATION, GapStatus.UNAVAILABLE,
                          "Supply the target website to assess brand-domain citations.")
    usable = [p for p in attribution.responses if p.usable]
    if not usable:
        return GapFinding(GapCategory.CITATION, GapStatus.UNAVAILABLE,
                          "No usable AI responses were available to assess citation attribution.")
    if all(p.citation_state is CitationState.UNAVAILABLE for p in usable):
        return GapFinding(GapCategory.CITATION, GapStatus.UNAVAILABLE,
                          "Citation availability was unavailable for all analyzed responses; a "
                          "citation gap could not be assessed.")
    assessable = [p for p in usable if p.citation_state is not CitationState.UNAVAILABLE and p.target_mentioned]
    if not assessable:
        return GapFinding(GapCategory.CITATION, GapStatus.UNAVAILABLE,
                          "The target brand was not mentioned in any response for which citation "
                          "availability was known; a citation gap could not be assessed.")
    no_target_cite = sum(1 for p in assessable if not p.cites_target)
    competitor_cited = sum(1 for p in assessable if p.cites_competitor)
    if no_target_cite or competitor_cited:
        bits: list[str] = []
        if no_target_cite:
            bits.append(f"{no_target_cite} response(s): target mentioned but no target-domain citation observed")
        if competitor_cited:
            bits.append(f"{competitor_cited} response(s): a competitor-domain citation observed while the target was mentioned")
        return GapFinding(GapCategory.CITATION, GapStatus.OBSERVED,
                          "A citation attribution gap was observed in responses where the target was "
                          "mentioned and citation availability was known.", evidence=tuple(bits))
    return GapFinding(GapCategory.CITATION, GapStatus.NOT_OBSERVED,
                      "Where the target was mentioned and citation availability was known, "
                      "target-domain citations were observed and no competitor-only citation pattern "
                      "was observed.")


def _schema_type_sources(pages: Iterable[PageEvidence]) -> tuple[str, ...]:
    """"<type> (on <url>)" for the first crawled page each type was seen on."""
    seen: dict[str, str] = {}
    for pe in pages:
        for t in _page_schema_types(pe):
            seen.setdefault(t, pe.url)
    return tuple(f"{t} (on {url})" for t, url in seen.items())


def _structured_data_gap(tgt_ok, target_evidence) -> GapFinding:
    if not tgt_ok:
        return GapFinding(GapCategory.STRUCTURED_DATA, GapStatus.UNAVAILABLE,
                          "Target website evidence was not available to check for structured data.")
    observed = _schema_types(target_evidence)
    if observed:
        lower = {t.casefold() for t in observed}
        not_seen = tuple(t for t in _COMMON_SCHEMA_TYPES if t.casefold() not in lower)
        evidence = (tuple(f"observed: {t}" for t in _schema_type_sources(target_evidence))
                    + tuple(f"not observed: {t}" for t in not_seen))
        return GapFinding(GapCategory.STRUCTURED_DATA, GapStatus.NOT_OBSERVED,
                          "Structured data was observed in the target website evidence.", evidence=evidence)
    return GapFinding(GapCategory.STRUCTURED_DATA, GapStatus.OBSERVED,
                      "No valid structured data (JSON-LD) was observed on any of the crawled target "
                      "website pages (probable structured-data gap).")


def _competitor_gap(brand, target_evidence, tgt_ok, tgt_terms, comp_ev) -> GapFinding:
    if not _has_evidence(comp_ev):
        return GapFinding(GapCategory.COMPETITOR_CONTENT, GapStatus.UNAVAILABLE,
                          f"Competitor website evidence for {brand} was not available for comparison.",
                          competitor=brand)
    if not tgt_ok:
        return GapFinding(GapCategory.COMPETITOR_CONTENT, GapStatus.UNAVAILABLE,
                          f"Target website evidence was not available to compare against competitor {brand}.",
                          competitor=brand)
    advantages: list[str] = []
    extra_terms = _evidence_terms(comp_ev) - tgt_terms
    if extra_terms:
        advantages.append("topic/heading terms present for the competitor but not observed on the target: "
                          + ", ".join(sorted(extra_terms)[:_MAX_EVIDENCE_TERMS]))
    comp_faq_page = _faq_page(comp_ev)
    if comp_faq_page is not None and not _has_faq_evidence(target_evidence):
        advantages.append(f"FAQ evidence observed for the competitor (on {comp_faq_page.url}) "
                          "but not observed on the target")
    comp_product_page = _product_page(comp_ev)
    if comp_product_page is not None and not _has_product_evidence(target_evidence):
        advantages.append(f"product-information signals observed for the competitor (on {comp_product_page.url}) "
                          "but not observed on the target")
    tgt_schema = {t.casefold() for t in _schema_types(target_evidence)}
    extra_schema = tuple(t for t in _schema_types(comp_ev) if t.casefold() not in tgt_schema)
    if extra_schema:
        advantages.append("structured-data types observed for the competitor but not observed on the target: "
                          + ", ".join(extra_schema))
    if advantages:
        return GapFinding(GapCategory.COMPETITOR_CONTENT, GapStatus.OBSERVED,
                          f"Competitor evidence advantage observed for {brand}.",
                          evidence=tuple(advantages), competitor=brand)
    return GapFinding(GapCategory.COMPETITOR_CONTENT, GapStatus.NOT_OBSERVED,
                      f"No competitor evidence advantage was observed for {brand} relative to the "
                      "target website evidence.", competitor=brand)


# ---------------------------------------------------------------------------
# LLM-grounded reasoning (Phase 3) -- separate from, and after, the
# deterministic classification above.
# ---------------------------------------------------------------------------
class _ReasoningItem(BaseModel):
    """Validation shape for one LLM-generated finding elaboration. Category
    and status are the existing enums -- Pydantic rejects any value the LLM
    invents that isn't one of them, and the caller additionally checks the
    values match the finding the text was generated for.
    """

    category: GapCategory
    status: GapStatus
    summary: str = Field(..., min_length=1)


def _reasoning_prompt(target_brand: str, finding: GapFinding) -> str:
    evidence_lines = "\n".join(f"- {item}" for item in finding.evidence) or "(none)"
    competitor_line = f"Competitor being compared: {finding.competitor}\n" if finding.competitor else ""
    return (
        f"You are elaborating on one automatically-detected AI-search-visibility gap for the "
        f"brand {target_brand!r}. Category: {finding.category.value}. "
        f"{competitor_line}"
        f"Deterministically-observed evidence (this is the ONLY information you may use -- do not "
        f"introduce any fact, page, or claim not listed here):\n{evidence_lines}\n\n"
        f"Base fact already established: {finding.summary!r}\n\n"
        "Write a short (2-3 sentence) elaboration of why this gap matters for AI search "
        "visibility, grounded only in the evidence above. Do not claim to know why any AI model "
        "produced a given answer, and do not guarantee any change in ranking or citation.\n"
        "Respond with ONLY a JSON object (no prose, no markdown code fence) with exactly three "
        f'keys: "category" (must be exactly {finding.category.value!r}), "status" (must be exactly '
        f'{finding.status.value!r}), and "summary" (your elaboration text).'
    )


class _AdditionalGapItem(BaseModel):
    """Validation shape for one LLM-identified additional gap. Category and
    status are the existing enums -- Pydantic rejects any value the LLM
    invents that isn't one of them. ``competitor`` is free text because it
    must be cross-checked against the report's actual competitor list,
    which Pydantic alone cannot express; that check happens in
    :func:`generate_gap_reasoning`.
    """

    category: GapCategory
    status: GapStatus
    summary: str = Field(..., min_length=1)
    evidence: list[str] = Field(default_factory=list)
    competitor: Optional[str] = None


def _evidence_snapshot(
    responses: Iterable[Union[AIResponse, ResponseRecord]],
    *,
    attribution: AttributionSummary,
    target_evidence: tuple[PageEvidence, ...],
    competitor_evidence: Mapping[str, tuple[PageEvidence, ...]],
) -> str:
    """A compact text summary of exactly the evidence ``analyze_gaps`` uses
    to build its findings -- the same term/schema extraction, just rendered
    as text instead of compared. Built from this module's own private
    helpers so it can never drift from what the deterministic check saw.
    """
    records = [r if isinstance(r, ResponseRecord) else ResponseRecord(r) for r in responses]
    tgt_terms = _evidence_terms(target_evidence)
    all_response_terms: set[str] = set()
    target_response_terms: set[str] = set()
    for record, ratt in zip(records, attribution.responses):
        if not ratt.usable:
            continue
        terms = _terms(record.response.answer)
        all_response_terms |= terms
        if ratt.target_mentioned:
            target_response_terms |= terms

    lines = [
        f"Target website evidence present: {_has_evidence(target_evidence)}",
        f"Target website term sample: {', '.join(_sample(tgt_terms)) or '(none)'}",
        f"Target structured-data types observed: {', '.join(_schema_types(target_evidence)) or '(none)'}",
        f"All analyzed-response term sample: {', '.join(_sample(all_response_terms)) or '(none)'}",
        f"Target-mentioning-response term sample: {', '.join(_sample(target_response_terms)) or '(none)'}",
        f"Target brand mention count across responses: {attribution.target_mention_count}",
    ]
    for brand in attribution.competitors:
        comp_ev = competitor_evidence.get(brand, ())
        comp_terms = _evidence_terms(comp_ev)
        lines.append(
            f"Competitor {brand} evidence present: {_has_evidence(comp_ev)}; "
            f"term sample: {', '.join(_sample(comp_terms)) or '(none)'}; "
            f"structured-data types: {', '.join(_schema_types(comp_ev)) or '(none)'}"
        )
    return "\n".join(lines)


def _additional_gaps_prompt(report: GapReport, evidence_snapshot: str) -> str:
    existing = "\n".join(
        f"- {f.category.value}: {f.status.value}" + (f" (competitor: {f.competitor})" if f.competitor else "")
        for f in report.findings
    )
    competitor_list = ", ".join(report.competitors) or "(none)"
    categories = ", ".join(c.value for c in GapCategory)
    return (
        f"You are reviewing AI-search-visibility gap analysis for the brand {report.target_brand!r}. "
        "A deterministic exact-token-overlap check already produced the following findings -- do not "
        "repeat any of these:\n"
        f"{existing}\n\n"
        "Deterministically-extracted evidence (this is the ONLY information you may use -- do not "
        "introduce any fact, page, term, or claim not implied by this evidence):\n"
        f"{evidence_snapshot}\n\n"
        "Using ONLY this evidence, identify at most 3 ADDITIONAL, DISTINCT visibility gaps that the "
        "exact-token-overlap check above may have missed -- for example because the evidence expresses "
        "the same concept in different wording. Every item you return must have status \"OBSERVED\"; do "
        f"not propose NOT_OBSERVED or UNAVAILABLE items here. Category must be one of: {categories}. If "
        f"category is \"{GapCategory.COMPETITOR_CONTENT.value}\", \"competitor\" must be exactly one of: "
        f"{competitor_list}; for every other category, set \"competitor\" to null. If you find no "
        "additional gaps, respond with an empty JSON array.\n"
        "Respond with ONLY a JSON array (no prose, no markdown code fence) of objects, each with keys "
        '"category", "status", "summary" (2-3 sentences), "evidence" (a JSON array of short evidence '
        'strings drawn only from the evidence above), and "competitor" (as described above).'
    )


def generate_gap_reasoning(
    report: GapReport,
    *,
    responses: Iterable[Union[AIResponse, ResponseRecord]] = (),
    attribution: Optional[AttributionSummary] = None,
    target_evidence: tuple[PageEvidence, ...] = (),
    competitor_evidence: Optional[Mapping[str, tuple[PageEvidence, ...]]] = None,
) -> GapReport:
    """Enrich a deterministic ``GapReport`` with LLM-grounded reasoning
    (Phase 3), in two parts:

    1. Replace each OBSERVED finding's `summary` with an LLM-grounded
       elaboration. NOT_OBSERVED / UNAVAILABLE findings pass through
       unchanged -- there is no gap evidence to elaborate on. Makes one LLM
       call (via `collectors.failover`) per OBSERVED finding; on failure or
       a category/status mismatch, the finding's original deterministic
       summary is kept with an appended note that elaboration was
       unavailable -- never a fabricated explanation.
    2. If ``attribution`` is given (the same evidence ``analyze_gaps`` used
       to build ``report``), make one further LLM call asking whether any
       ADDITIONAL gap exists that the deterministic check missed. Accepted
       candidates are appended as new findings with
       ``detection_method=DetectionMethod.LLM_GROUNDED`` and
       ``status=GapStatus.OBSERVED`` -- never merged into or replacing a
       deterministic finding. On total provider failure, or if
       ``attribution`` is omitted, no additional findings are added.
    """
    from collectors.failover import generate_structured

    new_findings: list[GapFinding] = []
    for finding in report.findings:
        if finding.status is not GapStatus.OBSERVED:
            new_findings.append(finding)
            continue

        result, error = generate_structured(
            _reasoning_prompt(report.target_brand, finding), model=_ReasoningItem
        )
        if result is not None and result.category == finding.category and result.status == finding.status:
            new_findings.append(replace(finding, summary=result.summary))
        else:
            reason = error or "LLM output did not match the expected category/status"
            new_findings.append(
                replace(finding, summary=f"{finding.summary} (LLM-generated elaboration unavailable: {reason})")
            )

    if attribution is not None:
        snapshot = _evidence_snapshot(
            responses,
            attribution=attribution,
            target_evidence=target_evidence,
            competitor_evidence=competitor_evidence or {},
        )
        candidates, _error = generate_structured(
            _additional_gaps_prompt(report, snapshot), model=_AdditionalGapItem, as_list=True
        )
        for candidate in candidates or []:
            if candidate.status is not GapStatus.OBSERVED:
                continue
            if candidate.category is GapCategory.COMPETITOR_CONTENT:
                if candidate.competitor not in report.competitors:
                    continue
            elif candidate.competitor is not None:
                continue
            new_findings.append(
                GapFinding(
                    candidate.category,
                    candidate.status,
                    candidate.summary,
                    evidence=tuple(candidate.evidence),
                    competitor=candidate.competitor,
                    detection_method=DetectionMethod.LLM_GROUNDED,
                )
            )

    return replace(report, findings=tuple(new_findings))
