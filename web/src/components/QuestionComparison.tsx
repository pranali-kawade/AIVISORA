"use client";

import { useState } from "react";
import { AnswerText } from "./PromptsPanel";
import { providerLabel } from "./TrackCharts";
import type { AIResponse, PipelineState } from "@/lib/pipeline-types";

function mentionFor(response: AIResponse, brand: string) {
  return response.brand_mentions?.find((mention) => mention.brand_name === brand);
}

function isUsable(response: AIResponse) {
  return response.success && Boolean(response.answer?.trim());
}

function modelKey(response: AIResponse) {
  return JSON.stringify([response.source_type, response.model_name, response.country ?? null]);
}

interface EvidenceSelection {
  promptId: string;
  brand: string | null;
  model?: string;
}

export default function QuestionComparison({ state, view }: { state: PipelineState; view: "questions" | "fixes" }) {
  const [selection, setSelection] = useState<EvidenceSelection | null>(null);
  const target = state.target_brand;
  const brands = [...new Set([target, ...state.competitors])];
  const branded = new Set(state.branded_prompt_ids ?? []);
  const responses = state.analyzed_responses ?? state.ai_responses ?? [];
  const rows = (state.prompts ?? []).map((prompt) => ({
    ...prompt,
    answers: responses.filter((response) => response.prompt_id === prompt.prompt_id),
  }));
  if (!rows.length) return null;

  const models = [...new Map(responses.map((response) => [modelKey(response), response])).entries()];

  const opportunities = rows.flatMap((row) => {
    if (branded.has(row.prompt_id)) return [];
    const misses = row.answers.filter((response) => isUsable(response) && !mentionFor(response, target)?.mentioned);
    return brands.slice(1).flatMap((brand) => {
      const evidence = misses.filter((response) => mentionFor(response, brand)?.mentioned);
      if (!evidence.length) return [];
      const recommendations = evidence.filter((response) => mentionFor(response, brand)?.recommended === true);
      return [{ row, brand, evidence, recommendations }];
    });
  });
  opportunities.sort((a, b) => b.evidence.length - a.evidence.length || b.recommendations.length - a.recommendations.length);
  const lead = opportunities[0];
  const selectedRow = rows.find((row) => row.prompt_id === selection?.promptId);
  const page = state.edit_page?.prompt_id === lead?.row.prompt_id
    ? state.website_data?.find((candidate) => candidate.url === state.edit_page?.url)
    : undefined;

  function evidenceLink(promptId: string, brand: string, label: string, accessibleLabel = label) {
    return <a href="#question-answer-evidence" aria-label={accessibleLabel} onClick={() => setSelection({ promptId, brand })}
      className="font-medium text-accent underline decoration-from-font underline-offset-4 focus-visible:outline-2">
      {label}
    </a>;
  }

  return (
    <section aria-label="Question-level comparison" className="space-y-5">
      {view === "fixes" && (lead ? (
        <div className="border border-accent/35 bg-accent/5 p-5 sm:p-6">
          <h3 className="text-lg font-semibold">First fix</h3>
          <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-[6rem_1fr]">
            <dt className="font-semibold">Signal</dt>
            <dd>{lead.brand} appeared without {target} in <strong>{lead.evidence.length}/{lead.row.answers.filter(isUsable).length}</strong> usable answers.</dd>
            <dt className="font-semibold">Page</dt>
            <dd>{page ? <a className="text-accent underline" href={page.url} target="_blank" rel="noreferrer">{page.title || page.url}</a> : state.website ? "No relevant first-party page verified yet." : "A website URL is needed to find the page."}</dd>
            <dt className="font-semibold">Edit</dt>
            <dd>Add one FAQ answering the buyer question with a verified example or limit.</dd>
            <dt className="font-semibold">Question</dt>
            <dd>{lead.row.prompt}</dd>
          </dl>
          <div className="mt-4 text-sm">{evidenceLink(lead.row.prompt_id, lead.brand, "Open answer evidence")}</div>
        </div>
      ) : (
        <p className="text-sm text-[var(--chart-text-secondary)]">
          This run found no discovery answer that mentioned a tracked competitor while omitting {target}. Run more buyer questions to look for a specific edit.
        </p>
      ))}

      {view === "questions" && models.length > 0 && (
        <div className="report-panel">
          <div className="p-4">
            <h3 className="font-semibold">Answers by model</h3>
            <p className="mt-1 text-sm">Select a cell to inspect the answer or provider error.</p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead className="bg-[var(--workspace-tint)]">
                <tr>
                  <th scope="col" className="p-3 text-left">Buyer question</th>
                  {models.map(([key, model]) => (
                    <th scope="col" key={key} className="min-w-36 p-3 text-left">
                      {providerLabel(model.source_type)}
                      <span className="block text-xs font-normal">{[model.model_name, model.country].filter(Boolean).join(" · ")}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.prompt_id} className="border-t border-[var(--chart-grid)]">
                    <th scope="row" className="min-w-44 p-3 text-left font-medium">{row.prompt}</th>
                    {models.map(([key]) => {
                      const attempts = row.answers.filter((answer) => modelKey(answer) === key);
                      const usable = attempts.filter(isUsable);
                      const mentions = usable.filter((answer) => mentionFor(answer, target)?.mentioned).length;
                      const citations = usable.filter((answer) => answer.citations.some((citation) => citation.url)).length;
                      return (
                        <td key={key} className="p-3 align-top">
                          {attempts.length ? (
                            <a href="#question-answer-evidence" className="report-matrix-cell" onClick={() => setSelection({ promptId: row.prompt_id, brand: target, model: key })}>
                              <strong>{usable.length ? `${mentions} / ${usable.length} mention ${target}` : "No usable answer"}</strong>
                              <span>{citations ? `${citations} with sources` : "No linked sources"}{attempts.length > usable.length ? ` · ${attempts.length - usable.length} failed` : ""}</span>
                            </a>
                          ) : <span className="text-xs">Not recorded</span>}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {view === "questions" && <details className="overflow-hidden report-panel report-disclosure">
        <summary>Compare brand mentions by question</summary>
        <div className="p-4">
          <h3 className="font-semibold">Who showed up for each question?</h3>
          <p className="mt-1 text-sm text-[var(--chart-text-secondary)]">Each cell counts mentions out of usable answers. Select a cell to see the provider answers.</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-max border-collapse text-sm">
            <thead className="bg-black/5 dark:bg-white/5">
              <tr>
                <th scope="col" className="px-4 py-2 text-left">Buyer question</th>
                {brands.map((brand) => <th scope="col" key={brand} className={`px-3 py-2 ${brand === target ? "text-accent" : ""}`}>{brand}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const usable = row.answers.filter(isUsable);
                return (
                  <tr key={row.prompt_id} className="border-t border-[var(--chart-grid)]">
                    <th scope="row" className="max-w-[18rem] whitespace-normal px-4 py-3 text-left font-medium">
                      {row.prompt}
                      {branded.has(row.prompt_id) && <span className="mt-1 block text-xs text-[var(--chart-text-secondary)]">Names a brand</span>}
                    </th>
                    {brands.map((brand) => {
                      const hits = usable.filter((response) => mentionFor(response, brand)?.mentioned).length;
                      const recommended = usable.filter((response) => mentionFor(response, brand)?.recommended === true).length;
                      return <td key={brand} className="px-3 py-3 text-center tabular-nums">
                        {evidenceLink(row.prompt_id, brand, usable.length ? `${hits}/${usable.length}` : "No answers",
                          `${brand}: ${hits} mentions in ${usable.length} usable answers for ${row.prompt}`)}
                        {recommended > 0 && <p className="mt-1 text-xs text-[var(--chart-text-secondary)]">{recommended} recommended</p>}
                      </td>;
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </details>}

      <div id="question-answer-evidence" className="scroll-mt-4">
        {selectedRow && (
          <div className="space-y-3 report-panel p-4">
            <h3 className="font-semibold">Answer evidence{selection?.brand && ` for ${selection.brand}`}</h3>
            <p className="text-sm">{selectedRow.prompt}</p>
            {selectedRow.answers.filter((response) => !selection?.model || modelKey(response) === selection.model).map((response, index) => {
              const brand = selection?.brand;
              const mention = brand ? mentionFor(response, brand) : undefined;
              return (
                <div key={index} className="border-t border-[var(--chart-grid)] pt-3 text-sm">
                <details open={selection?.model ? true : undefined}>
                  <summary className="cursor-pointer font-medium">
                    {providerLabel(response.source_type)} · {!isUsable(response) ? "No usable answer" : mention?.recommended ? "Recommended" : mention?.mentioned ? "Mentioned" : "Absent"}
                  </summary>
                  <AnswerText response={response} />
                </details>
                {mention?.context_snippet && <blockquote className="mt-1 text-[var(--chart-text-secondary)]">{mention.context_snippet}</blockquote>}
                </div>
              );
            })}
            {!selectedRow.answers.length && <p className="text-sm">No provider attempts were recorded for this question.</p>}
          </div>
        )}
      </div>
    </section>
  );
}
