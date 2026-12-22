"use client";

import { Fragment, useState } from "react";
import ChangeForm from "./ChangeForm";
import FindingEvidence from "./FindingEvidence";
import { draftContent } from "@/lib/api";
import type { ActionPlan, DraftedContent, OptimizationAction, PageEvidence, PipelineState } from "@/lib/pipeline-types";

function highlightPlaceholders(text: string) {
  const parts = text.split(/(\[VERIFY:[^\]]*\])/g);
  return parts.map((part, i) =>
    part.startsWith("[VERIFY:") ? (
      <mark key={i} className="bg-amber-200 px-1 text-amber-950 dark:bg-amber-500/30 dark:text-amber-200">
        {part}
      </mark>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}

function descriptionSections(description: string) {
  const markers = ["WHAT:", "WHERE:", "HOW:"];
  const found = markers
    .map((m) => ({ m, start: description.indexOf(m) }))
    .filter((x) => x.start !== -1)
    .sort((a, b) => a.start - b.start);
  if (found.length === 0) return [{ label: null, text: description }];
  return found.map((f, i) => {
    const end = i + 1 < found.length ? found[i + 1].start : description.length;
    return { label: f.m.replace(":", ""), text: description.slice(f.start + f.m.length, end).trim() };
  });
}

function beforePage(action: OptimizationAction, targetPages: PageEvidence[], editUrl?: string): PageEvidence | null {
  const usable = targetPages.filter((page) => page.content_present);
  const pageTerms = {
    FAQ_GAP: /faq|frequently asked|help/i,
    PRODUCT_INFORMATION_GAP: /product|service|feature|pricing/i,
    COMPETITOR_CONTENT_GAP: /product|service|feature|integration/i,
  };
  if (["CONTENT_GAP", "FAQ_GAP", "EVIDENCE_GAP"].includes(action.category)) {
    return usable.find((page) => page.url === editUrl) ?? null;
  }
  const pattern = pageTerms[action.category as keyof typeof pageTerms];
  return (pattern && usable.find((page) => pattern.test([page.url, page.title, ...page.headings.h2].join(" "))))
    || usable[0] || null;
}

/** The single accent, graduated by priority rather than introducing new
 * hues -- HIGH gets the full accent, MEDIUM a muted version of it, LOW the
 * same neutral used for hairline dividers elsewhere. */
function priorityAccentColor(priority: string): string {
  if (priority === "HIGH") return "var(--accent)";
  if (priority === "MEDIUM") return "color-mix(in srgb, var(--accent) 45%, transparent)";
  return "var(--chart-grid)";
}

function priorityLabel(priority: string): string {
  const lower = priority.toLowerCase();
  return `${lower.charAt(0).toUpperCase()}${lower.slice(1)} priority`;
}

function DraftPreview({ before, draft }: { before: PageEvidence | null; draft: DraftedContent }) {
  if (draft.error) {
    return (
      <p className="mt-2 bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
        Draft unavailable: {draft.error}
      </p>
    );
  }
  const hasContent = draft.faq_pairs.length > 0 || draft.json_ld_suggestion || draft.meta_description;
  if (!hasContent) {
    return <p className="mt-2 text-sm text-[var(--chart-text-secondary)]">No draft content was generated.</p>;
  }
  return (
    <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-2">
      <div>
        <h5 className="mb-1 text-xs font-semibold text-[var(--chart-text-secondary)]">
          Before (current evidence{before ? ` — ${before.url}` : ""})
        </h5>
        <div className="border border-black/10 p-3 text-sm dark:border-white/15">
          <p>
            <span className="text-[var(--chart-text-secondary)]">Meta description: </span>
            {before?.meta_description ?? <em>none observed</em>}
          </p>
          <p className="mt-1">
            <span className="text-[var(--chart-text-secondary)]">Schema types: </span>
            {before?.schema_types.length ? before.schema_types.join(", ") : <em>none observed</em>}
          </p>
        </div>
      </div>
      <div>
        <h5 className="mb-1 text-xs font-semibold text-[var(--series-1)]">
          {"After (draft — needs fact-check)"}
        </h5>
        <div className="border border-[var(--series-1)]/40 p-3 text-sm">
          {draft.meta_description && <p>{highlightPlaceholders(draft.meta_description)}</p>}
          {draft.json_ld_suggestion && (
            <pre className="mt-2 overflow-x-auto bg-black/5 p-2 text-xs dark:bg-white/10">
              {draft.json_ld_suggestion}
            </pre>
          )}
          {draft.faq_pairs.length > 0 && (
            <dl className="mt-2 flex flex-col gap-2">
              {draft.faq_pairs.map(([q, a], i) => (
                <div key={i}>
                  <dt className="font-medium">{highlightPlaceholders(q)}</dt>
                  <dd className="text-[var(--chart-text-secondary)]">{highlightPlaceholders(a)}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      </div>
      <section className="mt-6 border border-black/10 p-3 dark:border-white/15">
        <h4 className="text-xs font-semibold text-[var(--chart-text-secondary)]">Not verifiable by this tool</h4>
        <ul className="mt-2 list-disc pl-5 text-sm text-[var(--chart-text-secondary)]">
          <li>Google Search Console and Bing Webmaster Tools registration.</li>
          <li>OpenAI&apos;s merchant program (only for brands that sell products; application-based; availability varies by region).</li>
          <li>Earning real third-party mentions (reviews, press, genuine community participation).</li>
        </ul>
        <p className="mt-2 text-xs text-[var(--chart-text-secondary)]">
          Prefer honest comparisons with a stated methodology, or placement in third-party lists — not self-ranked &quot;best X&quot; lists.
        </p>
      </section>
    </div>
  );
}

interface OptimizeActionsProps {
  plan: ActionPlan | null | undefined;
  targetPages: PageEvidence[];
  state: PipelineState;
  allowDraft: boolean;
  onRecordChange?: (action: string, note: string) => Promise<void>;
}

export default function OptimizeActions({ plan, targetPages, state, allowDraft, onRecordChange }: OptimizeActionsProps) {
  const [drafts, setDrafts] = useState<Record<number, { loading: boolean; result?: DraftedContent; error?: string }>>({});

  if (!plan || plan.actions.length === 0) {
    return <p className="text-sm text-[var(--chart-text-secondary)]">No optimization actions are available for this audit.</p>;
  }

  async function handleDraft(index: number, action: OptimizationAction) {
    setDrafts((prev) => ({ ...prev, [index]: { loading: true } }));
    const before = beforePage(action, targetPages, state.edit_page?.url);
    try {
      const result = await draftContent({
        category: action.category,
        status: "OBSERVED",
        summary: action.reason,
        evidence: [],
        competitor: action.competitor,
        pages: before
          ? [
              {
                url: before.url,
                title: before.title,
                meta_description: before.meta_description,
                headings: before.headings,
                sections: before.sections,
              },
            ]
          : [],
      });
      setDrafts((prev) => ({ ...prev, [index]: { loading: false, result } }));
    } catch (err) {
      setDrafts((prev) => ({ ...prev, [index]: { loading: false, error: err instanceof Error ? err.message : String(err) } }));
    }
  }

  let currentPriority: string | null = null;

  return (
    <div className="flex flex-col gap-4">
      {plan.actions.map((action, index) => {
        const showPriorityHeader = action.priority !== currentPriority;
        currentPriority = action.priority;
        const draftState = drafts[index];
        const before = beforePage(action, targetPages, state.edit_page?.url);
        return (
          <div key={index}>
            {showPriorityHeader && (
              <h4 className="mt-2 mb-2 text-xs font-semibold text-[var(--chart-text-secondary)]">{priorityLabel(action.priority)}</h4>
            )}
            <details
              className="border-l-2 py-1 pl-4"
              style={{ borderLeftColor: priorityAccentColor(action.priority) }}
            >
              <summary className="cursor-pointer font-medium">{action.title}</summary>
              {descriptionSections(action.description).map((section, i) => (
                <p key={i} className="mt-1 text-sm">
                  {section.label && <span className="font-semibold">{section.label}: </span>}
                  {section.text}
                </p>
              ))}
              <p className="mt-1 text-sm text-[var(--chart-text-secondary)]">
                <span className="font-semibold">Why: </span>
                {action.reason}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[var(--chart-text-secondary)]">
                {action.expected_impact !== "UNKNOWN" && <span>Expected impact: {action.expected_impact}</span>}
                {action.competitor && <span>Competitor: {action.competitor}</span>}
              </div>

              {before && action.kind === "OPTIMIZATION" && (
                <p className="mt-2 break-all text-xs">Candidate target page · {before.url}{before.headings.h1[0] && ` · ${before.headings.h1[0]}`}</p>
              )}
              <FindingEvidence category={action.category} competitor={action.competitor} state={state} />
              {onRecordChange && action.kind === "OPTIMIZATION" && (
                <ChangeForm onRecord={(note) => onRecordChange(action.title, note)} />
              )}
              {allowDraft && action.kind === "OPTIMIZATION" && (
                <button
                  onClick={() => handleDraft(index, action)}
                  disabled={draftState?.loading}
                  className="mt-3 border border-[var(--series-1)] px-3 py-1 text-xs font-medium text-[var(--series-1)] disabled:opacity-50"
                >
                  {draftState?.loading ? "Drafting…" : "Draft FAQ / schema content (opt-in)"}
                </button>
              )}
              {draftState?.error && <p className="mt-2 text-sm text-red-600">{draftState.error}</p>}
              {draftState?.result && <DraftPreview before={before} draft={draftState.result} />}
            </details>
          </div>
        );
      })}

    </div>
  );
}
