"""LLM-drafted OPTIMIZE content fragments (Phase 5).

Turns one Phase 7 ``GapFinding`` plus the already-extracted website evidence
for its pages into short DRAFT content fragments a website owner could use
to address the gap -- FAQ question/answer pairs, one JSON-LD suggestion,
and one meta description. This is drafting assistance, never a rewritten
page: every fragment is grounded ONLY in facts already present in the
supplied evidence (title, meta description, headings, sections), and any
concrete fact not present there (a price, a number, a policy detail) must
come back as an explicit "[VERIFY: ...]" placeholder rather than an
invented value -- the LLM is instructed accordingly, and the result is
always labelled as a draft that needs a human fact-check before use, never
presented as verified or final. On a total provider failure, an empty
draft with an honest error is returned -- never fabricated content.

``pages`` is duck-typed like ``crawler.parser.PageEvidence`` (``.url`` /
``.title`` / ``.meta_description`` / ``.headings.h1`` / ``.h2`` / ``.h3`` /
``.sections``) so this module needs no import from ``crawler`` and works
equally with a real ``PageEvidence`` or the API layer's own lightweight
input model for the same shape.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from pydantic import BaseModel, Field

from analysis.gaps import GapFinding


class _FAQPairDraft(BaseModel):
    question: str = Field(..., min_length=1)
    answer: str = Field(..., min_length=1)


class _ContentDraft(BaseModel):
    """Validation shape for the LLM-drafted content. Free-text fields only
    -- there is no fixed enum to constrain here, unlike gap/action
    generation.
    """

    faq_pairs: list[_FAQPairDraft] = Field(default_factory=list)
    json_ld_suggestion: Optional[str] = None
    meta_description: Optional[str] = Field(default=None, max_length=300)


@dataclass(frozen=True)
class DraftedContent:
    category: str
    faq_pairs: tuple[tuple[str, str], ...]
    json_ld_suggestion: Optional[str]
    meta_description: Optional[str]
    source_pages: tuple[str, ...]
    needs_fact_check: bool = True
    error: Optional[str] = None


def _page_summary(page: Any) -> str:
    headings = getattr(page, "headings", None)
    h1 = ", ".join(getattr(headings, "h1", []) or []) or "(none)"
    h2 = ", ".join(getattr(headings, "h2", []) or []) or "(none)"
    sections = " | ".join((getattr(page, "sections", None) or [])[:5]) or "(none)"
    return (
        f"Page: {getattr(page, 'url', '(unknown url)')}\n"
        f"  title: {getattr(page, 'title', None)!r}\n"
        f"  meta_description: {getattr(page, 'meta_description', None)!r}\n"
        f"  h1: {h1}\n  h2: {h2}\n  sections (excerpt): {sections}"
    )


def _draft_prompt(finding: GapFinding, pages: Iterable[Any]) -> str:
    page_text = "\n\n".join(_page_summary(p) for p in pages) or "(no page evidence available)"
    evidence_lines = "\n".join(f"- {item}" for item in finding.evidence) or "(none)"
    return (
        "You are drafting short website content fragments to help address one automatically "
        f"detected AI-search-visibility gap. Gap category: {finding.category.value}. "
        f"Deterministic finding: {finding.summary!r}\n"
        f"Finding evidence:\n{evidence_lines}\n\n"
        f"Already-extracted website evidence (the ONLY source of facts you may use):\n{page_text}\n\n"
        "Draft, using ONLY the facts above:\n"
        "- up to 3 FAQ question/answer pairs relevant to this gap.\n"
        "- one short JSON-LD suggestion (a schema.org snippet, as plain text) appropriate to this "
        "category, or omit it if none is appropriate.\n"
        "- one meta description (<=155 characters).\n"
        "For any concrete fact (a price, a number, a policy detail, a date) that is not present in "
        "the evidence above, write a placeholder like \"[VERIFY: describe what's needed]\" instead of "
        "inventing a value. Never state or imply that using this content guarantees any change in AI "
        "ranking, recommendation, citation, or visibility.\n"
        "Respond with ONLY a JSON object (no prose, no markdown code fence) with exactly the keys "
        '"faq_pairs" (array of {"question", "answer"}), "json_ld_suggestion" (string or null), and '
        '"meta_description" (string or null).'
    )


def draft_optimization_content(finding: GapFinding, pages: Iterable[Any] = ()) -> DraftedContent:
    """Draft OPTIMIZE content fragments for one finding, grounded only in
    ``pages``. Always returns a :class:`DraftedContent` with
    ``needs_fact_check=True`` -- never raises, never fabricates a fact
    beyond what the evidence contains, and reports a clean ``error`` (with
    every other field empty) on a total provider failure.
    """
    from collectors.failover import generate_structured

    pages = list(pages)
    result, error = generate_structured(_draft_prompt(finding, pages), model=_ContentDraft)
    source_pages = tuple(getattr(p, "url", "") for p in pages if getattr(p, "url", ""))

    if result is None:
        return DraftedContent(
            category=finding.category.value,
            faq_pairs=(),
            json_ld_suggestion=None,
            meta_description=None,
            source_pages=source_pages,
            needs_fact_check=True,
            error=error,
        )

    return DraftedContent(
        category=finding.category.value,
        faq_pairs=tuple((pair.question, pair.answer) for pair in result.faq_pairs),
        json_ld_suggestion=result.json_ld_suggestion,
        meta_description=result.meta_description,
        source_pages=source_pages,
        needs_fact_check=True,
        error=None,
    )
