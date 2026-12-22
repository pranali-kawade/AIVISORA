"""Action planner (Phase 8 -- OPTIMIZE) with LLM-drafted action text (Phase 3).

Converts the observable / probable gaps produced by Phase 7
(``analysis.gaps.GapReport``) into a small, prioritized set of optimization
actions. It answers "what should the website owner address based on the
detected gaps?" -- it never claims an action will guarantee AI ranking,
recommendation, citation, or visibility (CLAUDE.md section 1, section 6).

Priority, expected impact, action kind, implementation area, and ordering
are all deterministic Python lookups (unchanged from Phase 8) -- the LLM
never decides these. Only the action's title/description/reason NARRATIVE
is now drafted by the LLM failover helper (``collectors.failover``),
grounded only in the triggering finding's own evidence, and the "no
guarantee" disclaimer is appended in Python code after the LLM response --
never left to the model. A total provider failure degrades to a clearly
labelled placeholder, never fabricated guidance.

Gap-status handling (CLAUDE.md / Phase 7 contract):
* OBSERVED     -> one optimization action.
* NOT_OBSERVED -> no action.
* UNAVAILABLE  -> no optimization action. Optionally (opt-in) a clearly
  labelled evidence-collection action, never an optimization "fix".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from analysis.gaps import GapCategory, GapFinding, GapReport, GapStatus


class Priority(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ImpactLevel(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class ActionKind(str, Enum):
    OPTIMIZATION = "OPTIMIZATION"            # address an OBSERVED gap
    EVIDENCE_COLLECTION = "EVIDENCE_COLLECTION"  # gather input an UNAVAILABLE finding lacked


@dataclass(frozen=True)
class OptimizationAction:
    category: GapCategory
    area: str                 # implementation area, e.g. "content", "faq"
    title: str
    description: str
    reason: str               # the Phase 7 finding's own evidence-based wording
    priority: Priority
    expected_impact: ImpactLevel
    kind: ActionKind
    competitor: Optional[str] = None  # set for competitor-content actions


@dataclass(frozen=True)
class ActionPlan:
    target_brand: str
    competitors: tuple[str, ...]
    actions: tuple[OptimizationAction, ...]  # ordered HIGH -> MEDIUM -> LOW, then Phase 7 finding order


# --- deterministic lookup tables -------------------------------------------
# Implementation area per gap category (1:1 with the category, but reported
# explicitly because it names *where the owner acts*, not the gap taxonomy).
_AREA = {
    GapCategory.CONTENT: "content",
    GapCategory.PRODUCT_INFORMATION: "product_information",
    GapCategory.FAQ: "faq",
    GapCategory.EVIDENCE: "evidence",
    GapCategory.CITATION: "citation",
    GapCategory.STRUCTURED_DATA: "structured_data",
    GapCategory.COMPETITOR_CONTENT: "competitor_content",
    GapCategory.CRAWLER_ACCESS: "crawler_access",
    GapCategory.ON_PAGE_BASICS: "on_page_basics",
}

# Priority tiers.  CITATION and COMPETITOR_CONTENT gaps are the ones most
# directly tied to how AI systems attribute and compare sources -> HIGH.
# Concrete on-page information / structure gaps -> MEDIUM.  The content
# term-overlap comparison is the broadest, most over-reporting signal -> LOW.
_PRIORITY = {
    GapCategory.CITATION: Priority.HIGH,
    GapCategory.COMPETITOR_CONTENT: Priority.HIGH,
    GapCategory.PRODUCT_INFORMATION: Priority.MEDIUM,
    GapCategory.FAQ: Priority.MEDIUM,
    GapCategory.EVIDENCE: Priority.MEDIUM,
    GapCategory.STRUCTURED_DATA: Priority.MEDIUM,
    GapCategory.CONTENT: Priority.LOW,
    GapCategory.CRAWLER_ACCESS: Priority.HIGH,
    GapCategory.ON_PAGE_BASICS: Priority.MEDIUM,
}
_PRIORITY_RANK = {Priority.HIGH: 0, Priority.MEDIUM: 1, Priority.LOW: 2}

# Qualitative expected impact.  "UNKNOWN" where the outcome is outside the
# owner's deterministic control (whether an AI system cites a page).
_IMPACT = {
    GapCategory.CITATION: ImpactLevel.UNKNOWN,
    GapCategory.COMPETITOR_CONTENT: ImpactLevel.MEDIUM,
    GapCategory.PRODUCT_INFORMATION: ImpactLevel.MEDIUM,
    GapCategory.FAQ: ImpactLevel.MEDIUM,
    GapCategory.EVIDENCE: ImpactLevel.MEDIUM,
    GapCategory.STRUCTURED_DATA: ImpactLevel.MEDIUM,
    GapCategory.CONTENT: ImpactLevel.LOW,
    GapCategory.CRAWLER_ACCESS: ImpactLevel.HIGH,
    GapCategory.ON_PAGE_BASICS: ImpactLevel.MEDIUM,
}

_GUIDANCE = {
    GapCategory.CONTENT: ("Cover recurring buyer questions", "Add concise answers and concrete examples to the relevant product or guide page. Confirm each topic fits the product before publishing."),
    GapCategory.PRODUCT_INFORMATION: ("Clarify what the product offers", "On the product page, document supported use cases, features, prerequisites and limits using verifiable product information."),
    GapCategory.FAQ: ("Answer common buyer questions", "Add answers based on actual support and sales questions to the existing informational or help page."),
    GapCategory.EVIDENCE: ("Support product claims with evidence", "Add documentation, examples or attributable results beside claims on the relevant page."),
    GapCategory.CITATION: ("Review the pages cited for these prompts", "Inspect the cited pages and the equivalent pages on your site. Add missing, verified facts or clearer documentation where the prompts reveal an information gap."),
    GapCategory.STRUCTURED_DATA: ("Validate structured data", "Check markup against the visible content and add applicable schema types with accurate values."),
    GapCategory.COMPETITOR_CONTENT: ("Review the competitor's evidence advantage", "Compare the cited or crawled competitor page with the corresponding page on your site. Document equivalent capabilities if verified, including setup steps and limitations."),
    GapCategory.CRAWLER_ACCESS: ("Review search crawler access", "Check the intended search crawler's robots directives and access logs for the page."),
    GapCategory.ON_PAGE_BASICS: ("Improve page titles and descriptions", "Give each relevant page a distinct title and a concise description that matches its visible content."),
}


_NO_GUARANTEE = (
    " It does not guarantee any change in AI ranking, recommendation, citation, or visibility."
)


def _terms_phrase(terms: tuple[str, ...], limit: int = 8) -> str:
    """A short, comma-joined preview of already-observed evidence terms."""
    return ", ".join(list(terms)[:limit])


def _schema_types_for(product_status, faq_status) -> str:
    """schema.org types to recommend, chosen from what the report's own
    sibling findings show the site already has (NOT_OBSERVED product/FAQ
    gap == that content is present). Never invents content.
    """
    base = ["Organization", "WebSite", "BreadcrumbList"]
    ready: list[str] = []
    if product_status is GapStatus.NOT_OBSERVED:
        ready += ["Product", "Offer", "Review", "AggregateRating"]
    if faq_status is GapStatus.NOT_OBSERVED:
        ready.append("FAQPage")
    if ready:
        return ", ".join(base + ready)
    return ", ".join(base) + " (add Product/Offer/Review or FAQPage only once that content exists on the page)"


class _ActionContent(BaseModel):
    """Validation shape for the LLM-drafted narrative part of one action.
    Priority/impact/category/area are never asked of the LLM -- they stay
    the deterministic Python lookups below.
    """

    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)


def _action_prompt(
    finding: GapFinding,
    *,
    observed_terms: tuple[str, ...],
    product_status,
    faq_status,
) -> str:
    finding_terms = _terms_phrase(finding.evidence)
    theme_terms = _terms_phrase(observed_terms)
    grounding = [f"Gap category: {finding.category.value}", f"Deterministic finding: {finding.summary!r}"]
    if finding.competitor:
        grounding.append(f"Competitor being compared: {finding.competitor}")
    if finding.evidence:
        grounding.append("Observed evidence: " + "; ".join(finding.evidence))
    if finding_terms:
        grounding.append(f"Specific missing/observed terms: {finding_terms}")
    if theme_terms:
        grounding.append(f"Related topic themes from other findings: {theme_terms}")
    if finding.category is GapCategory.STRUCTURED_DATA:
        grounding.append(f"schema.org types already supportable by the site's own content: {_schema_types_for(product_status, faq_status)}")

    return (
        "You are drafting one website-optimization recommendation for a business that wants to "
        "improve how AI search systems represent it, based on a single automatically-detected gap. "
        "Use ONLY the grounding facts below -- never invent a website fact, page, or claim that "
        "is not listed here.\n\n"
        + "\n".join(f"- {line}" for line in grounding)
        + "\n\nWrite:\n"
        "- title: a short (<=12 word) action title.\n"
        "- description: concrete guidance structured as 'WHAT: ... WHERE: ... HOW: ...', grounded "
        "only in the facts above. Do not state or imply that this action guarantees any change in "
        "AI ranking, recommendation, citation, or visibility -- that disclaimer is added separately.\n"
        "- reason: one sentence on why this gap matters for AI search visibility, grounded only in "
        "the facts above. Never claim to know why a specific AI model produced its answer.\n\n"
        "Respond with ONLY a JSON object (no prose, no markdown code fence) with exactly the keys "
        '"title", "description", "reason".'
    )


def _optimization_action(
    finding: GapFinding,
    *,
    observed_terms: tuple[str, ...] = (),
    product_status=None,
    faq_status=None,
    enrich: bool = True,
) -> OptimizationAction:
    """Turn one OBSERVED finding into a concrete action. The narrative
    (title/description/reason) is drafted by the LLM failover helper,
    grounded only in the finding's own evidence; priority, impact, kind,
    area, and category stay the deterministic Python lookups below, and the
    "no guarantee" disclaimer is appended here in Python, never left to the
    model. On a total provider failure, the narrative degrades to a clearly
    labelled deterministic action.
    """
    from collectors.failover import generate_structured

    category = finding.category
    competitor = finding.competitor

    title, description = _GUIDANCE[category]
    reason = finding.summary
    if enrich:
        content, _ = generate_structured(
            _action_prompt(finding, observed_terms=observed_terms, product_status=product_status, faq_status=faq_status),
            model=_ActionContent,
        )
        if content is not None:
            title = content.title
            description = content.description
            reason = f"{finding.summary} {content.reason}"

    return OptimizationAction(
        category=category,
        area=_AREA[category],
        title=title,
        description=description + _NO_GUARANTEE,
        reason=reason,
        priority=_PRIORITY[category],
        expected_impact=_IMPACT[category],
        kind=ActionKind.OPTIMIZATION,
        competitor=competitor,
    )


def _evidence_collection_action(finding: GapFinding) -> OptimizationAction:
    area = _AREA[finding.category]
    competitor = finding.competitor
    scope = f"competitor {competitor}" if competitor else "the target"
    return OptimizationAction(
        category=finding.category,
        area=area,
        title=f"Collect the missing input evidence for {area} analysis",
        description=(
            f"Acquire or verify the website evidence for {scope} that this finding lacked, so the "
            f"{area} gap can be assessed. This is an evidence-collection step, not an optimization fix."
        ),
        reason=finding.summary,
        priority=Priority.LOW,
        expected_impact=ImpactLevel.UNKNOWN,
        kind=ActionKind.EVIDENCE_COLLECTION,
        competitor=competitor,
    )


def plan_actions(report: GapReport, *, include_evidence_collection: bool = False, enrich: bool = True) -> ActionPlan:
    """Build a prioritized :class:`ActionPlan` from a Phase 7 ``GapReport``.

    Only OBSERVED findings produce optimization actions. UNAVAILABLE findings
    are skipped unless ``include_evidence_collection`` is set, in which case
    each yields one clearly labelled EVIDENCE_COLLECTION action.
    """
    # Deterministic cross-finding context for more specific wording:
    # first-seen status per category, and the real terms already observed in
    # the CONTENT / EVIDENCE findings (used only as themed hints).
    status_by_category: dict[GapCategory, GapStatus] = {}
    for finding in report.findings:
        status_by_category.setdefault(finding.category, finding.status)
    observed_terms = tuple(sorted({
        term
        for finding in report.findings
        if finding.status is GapStatus.OBSERVED
        and finding.category in (GapCategory.CONTENT, GapCategory.EVIDENCE)
        for term in finding.evidence
    }))[:10]
    product_status = status_by_category.get(GapCategory.PRODUCT_INFORMATION)
    faq_status = status_by_category.get(GapCategory.FAQ)

    built: list[tuple[int, OptimizationAction]] = []
    for index, finding in enumerate(report.findings):
        if finding.status is GapStatus.OBSERVED:
            built.append((index, _optimization_action(
                finding,
                observed_terms=observed_terms,
                product_status=product_status,
                faq_status=faq_status,
                enrich=enrich,
            )))
        elif finding.status is GapStatus.UNAVAILABLE and include_evidence_collection:
            built.append((index, _evidence_collection_action(finding)))

    # De-duplicate identical actions (frozen dataclass -> hashable), keeping
    # the first occurrence, then order HIGH -> MEDIUM -> LOW, ties by finding order.
    seen: set[OptimizationAction] = set()
    unique: list[tuple[int, OptimizationAction]] = []
    for index, action in built:
        if action not in seen:
            seen.add(action)
            unique.append((index, action))
    unique.sort(key=lambda pair: (_PRIORITY_RANK[pair[1].priority], pair[0]))

    return ActionPlan(
        target_brand=report.target_brand,
        competitors=report.competitors,
        actions=tuple(action for _, action in unique),
    )
