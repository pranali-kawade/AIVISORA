"""LLM-driven prompt generation for AEO Radar (Phase 3).

Prompt *count* stays a deterministic Python parameter (CLAUDE.md: fan-out
and prompt counts are never LLM-decided). Prompt *content* now comes from
`collectors.failover` (one request per
provider, no retries), validated as `list[schemas.models.PromptItem]` via
Pydantic before anything downstream trusts it.

Per CLAUDE.md section 6 / the hard rules, a total provider failure is a
structured failure, not a crash and not fabricated content: this module
never raises for a provider outage, it returns whatever was validated
(possibly an empty list) and lets the caller see the degraded state.
Renumbering prompt ids and de-duplicating/truncating the returned list is
plain, deterministic Python -- the LLM never decides how many prompts
survive.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from collectors.failover import generate_structured
from schemas.models import PromptItem

_log = logging.getLogger("aeo_radar")

# Fixed, deterministic intent labels the generation prompt asks the LLM to
# spread its output across (kept from the old template era as guidance
# text, not as fill-in-the-blank templates).
INTENTS: list[str] = [
    "informational",
    "recommendation",
    "comparison",
    "use_case",
    "commercial",
]


class _GeneratedPrompt(BaseModel):
    """Validation shape for one LLM-generated prompt candidate.

    `prompt_id` is accepted but never trusted for downstream identity --
    `generate_prompts` always renumbers deterministically in Python.
    """

    prompt: str = Field(..., min_length=1)
    intent: str = Field(default="")


def _clean_list(values: list[str] | None) -> list[str]:
    """Strip, drop empties, and de-duplicate while preserving order."""
    if not values:
        return []
    cleaned = (v.strip() for v in values if v and v.strip())
    return list(dict.fromkeys(cleaned))


def _generation_prompt(
    brand: str,
    category: str,
    competitors: list[str],
    product: str | None,
    use_cases: list[str],
    requirements: list[str],
    prompt_count: int,
) -> str:
    lines = [
        "You are generating benchmark questions to test how AI search systems answer "
        "questions about a product category, so we can observe whether a target brand "
        f"is mentioned. Category: {category!r}. Target brand (for context only -- do "
        f"not force it into every question): {brand!r}.",
    ]
    if product:
        lines.append(f"Specific product/service in scope: {product!r}.")
    if competitors:
        lines.append(f"Known competitor brands (for comparison-style questions): {competitors}.")
    if use_cases:
        lines.append(f"Relevant use cases (for use-case-style questions): {use_cases}.")
    if requirements:
        lines.append(f"Relevant buyer requirements (for recommendation-style questions): {requirements}.")
    lines.append(
        "Generate exactly "
        f"{prompt_count} distinct, natural-language questions a real person might ask an "
        f"AI search assistant, spread as evenly as you can across these intents: {INTENTS}. "
        "Use realistic buyer needs to make the questions distinct. Ask for a concise response. "
        "Include a question asking for several products that fit a specific buyer need."
    )
    if competitors:
        lines.append("Keep most questions unbranded. A comparison question may name the target and one competitor.")
    else:
        lines.append("Keep every question unbranded. Use the category and use case without naming any brands.")
    lines.append(
        "Respond with ONLY a JSON array (no prose, no markdown code fence) of objects "
        'with exactly two keys: "prompt" (the question text) and "intent" (one of '
        f"{INTENTS}). Do not repeat a question. Do not include any other keys."
    )
    return "\n".join(lines)


def generate_prompts(
    brand: str,
    category: str,
    competitors: list[str] | None = None,
    product: str | None = None,
    use_cases: list[str] | None = None,
    requirements: list[str] | None = None,
    prompt_count: int = 10,
) -> list[PromptItem]:
    """Generate up to `prompt_count` PromptItem objects via the LLM failover
    helper. Raises ValueError only for invalid *inputs* (a caller mistake,
    e.g. an empty brand); a total LLM-provider outage is not an input error
    and is instead reported as an empty (or partial) result -- never a
    crash, never a fabricated fallback prompt set.
    """
    if not brand or not brand.strip():
        raise ValueError("brand must not be empty or whitespace-only")
    if not category or not category.strip():
        raise ValueError("category must not be empty or whitespace-only")
    if prompt_count <= 0:
        raise ValueError("prompt_count must be a positive integer greater than zero")

    competitors = _clean_list(competitors)
    use_cases = _clean_list(use_cases)
    requirements = _clean_list(requirements)
    product = product.strip() if product and product.strip() else None

    prompt_text = _generation_prompt(
        brand.strip(), category.strip(), competitors, product, use_cases, requirements, prompt_count
    )
    generated, error = generate_structured(prompt_text, model=_GeneratedPrompt, as_list=True)
    if generated is None:
        _log.warning("prompt generation failed: %s", error)
        return []

    # Deterministic post-processing: de-duplicate by text, cap at
    # prompt_count, and assign stable sequential ids -- the LLM's own
    # ordering/ids/count are never trusted directly.
    seen: set[str] = set()
    unique: list[_GeneratedPrompt] = []
    for item in generated:
        text = item.prompt.strip()
        if text and text not in seen:
            seen.add(text)
            unique.append(item)
    unique = unique[:prompt_count]

    if len(unique) < prompt_count:
        _log.warning(
            "prompt generation returned fewer usable prompts than requested (%d of %d)",
            len(unique), prompt_count,
        )

    return [
        PromptItem(
            prompt_id=f"P{i:03d}",
            prompt=item.prompt.strip(),
            intent=(item.intent.strip() or None),
        )
        for i, item in enumerate(unique, start=1)
    ]


def _fan_out_prompt(seed: PromptItem, fan_out_count: int) -> str:
    return (
        "A user asked an AI search assistant the following question:\n"
        f"{seed.prompt!r}\n\n"
        "Simulate how a retrieval-augmented / query fan-out system might decompose this "
        f"single question into {fan_out_count} more specific sub-queries it would search "
        "for separately, in order to assemble a full answer. Base the sub-queries only on "
        "the wording and topic of the original question -- do not introduce a specific "
        "brand unless the original question already named one.\n"
        "Respond with ONLY a JSON array (no prose, no markdown code fence) of objects with "
        'exactly one key: "prompt" (the sub-query text).'
    )


def fan_out_queries(seed: PromptItem, *, fan_out_count: int = 5) -> list[PromptItem]:
    """Simulated query fan-out (Phase 3): one LLM call decomposes `seed`
    into `fan_out_count` sub-queries (a Python parameter, never LLM-decided).

    This is a SIMULATED/ESTIMATED decomposition, not an observed real
    fan-out from any AI search system -- callers must label it as such.
    Returns `[]` (never fabricated sub-queries) if every provider fails.
    """
    if fan_out_count <= 0:
        raise ValueError("fan_out_count must be a positive integer greater than zero")

    generated, error = generate_structured(
        _fan_out_prompt(seed, fan_out_count), model=_GeneratedPrompt, as_list=True
    )
    if generated is None:
        _log.warning("query fan-out failed for %s: %s", seed.prompt_id, error)
        return []

    seen: set[str] = set()
    unique: list[_GeneratedPrompt] = []
    for item in generated:
        text = item.prompt.strip()
        if text and text not in seen:
            seen.add(text)
            unique.append(item)
    unique = unique[:fan_out_count]

    return [
        PromptItem(prompt_id=f"{seed.prompt_id}-F{i:02d}", prompt=item.prompt.strip(), intent="fan_out")
        for i, item in enumerate(unique, start=1)
    ]
