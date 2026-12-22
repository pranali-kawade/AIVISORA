"use client";

import { useState } from "react";
import { providerLabel } from "./TrackCharts";
import { runFanOut } from "@/lib/api";
import type { AIResponse, Citation, FanOutResult, PromptItem } from "@/lib/pipeline-types";

function citationLabel(citation: Citation) {
  return citation.title || citation.domain || citation.url || "Source";
}

export function AnswerText({ response }: { response: AIResponse }) {
  if (!response.answer) return <p className="mt-2">{response.error_message || "No answer returned."}</p>;

  const characters = Array.from(response.answer);
  const inline = response.citations.filter((citation) =>
    citation.url && typeof citation.end_index === "number" && citation.end_index > 0 && citation.end_index <= characters.length
  ).sort((a, b) => a.end_index! - b.end_index!);
  return (
    <>
      <p className="mt-2 whitespace-pre-wrap leading-relaxed">
        {inline.map((citation, index) => {
          const text = characters.slice(inline[index - 1]?.end_index ?? 0, citation.end_index!).join("");
          return <span key={index}>{text} <a href={citation.url!} target="_blank" rel="noreferrer" className="font-medium text-accent underline">[{index + 1}]</a></span>;
        })}
        {characters.slice(inline.at(-1)?.end_index ?? 0).join("")}
      </p>
      {response.citations.length > 0 ? (
        <ul className="mt-2 space-y-1 break-all">
          {response.citations.map((citation, index) => <li key={index}>
            {citation.url ? <a className="text-accent underline" href={citation.url} target="_blank" rel="noreferrer">{citationLabel(citation)}</a> : citationLabel(citation)}
          </li>)}
        </ul>
      ) : <p className="mt-2 text-[var(--chart-text-secondary)]">{response.citations_known ? "No citations observed" : "Citation data unavailable"}</p>}
    </>
  );
}

interface PromptsPanelProps {
  prompts: PromptItem[];
  responses: AIResponse[];
  targetBrand: string;
  brandedPromptIds: string[];
  enableFanOut: boolean;
}

export default function PromptsPanel({ prompts, responses, targetBrand, brandedPromptIds, enableFanOut }: PromptsPanelProps) {
  const [fanOut, setFanOut] = useState<Record<string, { loading: boolean; result?: FanOutResult; error?: string }>>({});

  if (prompts.length === 0) {
    return <p className="text-sm text-[var(--chart-text-secondary)]">No prompts were generated for this audit.</p>;
  }

  async function handleFanOut(prompt: PromptItem) {
    setFanOut((prev) => ({ ...prev, [prompt.prompt_id]: { loading: true } }));
    try {
      const result = await runFanOut({
        prompt_id: prompt.prompt_id,
        prompt: prompt.prompt,
        target_brand: targetBrand,
        fan_out_count: 5,
      });
      setFanOut((prev) => ({ ...prev, [prompt.prompt_id]: { loading: false, result } }));
    } catch (err) {
      setFanOut((prev) => ({
        ...prev,
        [prompt.prompt_id]: { loading: false, error: err instanceof Error ? err.message : String(err) },
      }));
    }
  }

  return (
    <ul className="flex flex-col divide-y divide-black/10 dark:divide-white/10">
      {prompts.map((prompt) => {
        const promptResponses = responses.filter((r) => r.prompt_id === prompt.prompt_id);
        const state = fanOut[prompt.prompt_id];
        return (
          <li key={prompt.prompt_id} id={`prompt-${prompt.prompt_id}`} className="scroll-mt-4 py-3 first:pt-0 last:pb-0">
            <p className="text-sm font-medium">{prompt.prompt}</p>
            <p className="text-xs text-[var(--chart-text-secondary)]">
              {brandedPromptIds.includes(prompt.prompt_id) ? "Branded prompt" : "Discovery prompt"}
              {prompt.intent && ` · ${prompt.intent}`}
            </p>

            {promptResponses.length > 0 && (
              <ul className="mt-2 flex flex-col gap-1">
                {promptResponses.map((response, i) => (
                  <li key={i} className="text-xs">
                    <details open={promptResponses.length === 1}>
                      <summary className="cursor-pointer font-medium">
                        {providerLabel(response.source_type)}{response.model_name && ` · ${response.model_name}`}
                        {!response.success && " · No usable answer"}
                      </summary>
                      <p className="mt-1 text-[var(--chart-text-secondary)]">
                        {new Date(response.timestamp).toLocaleString()}{response.country && ` · ${response.country}`}
                      </p>
                      <AnswerText response={response} />
                    </details>
                  </li>
                ))}
              </ul>
            )}

            {enableFanOut && <button
              onClick={() => handleFanOut(prompt)}
              disabled={state?.loading}
              className="mt-2 border border-[var(--series-1)] px-3 py-1 text-xs font-medium text-[var(--series-1)] disabled:opacity-50"
            >
              {state?.loading ? "Running fan-out…" : "Run query fan-out (simulated, opt-in)"}
            </button>}

            {state?.error && <p className="mt-1 text-xs text-red-600">{state.error}</p>}
            {state?.result && (
              <div className="mt-2 bg-black/5 p-2 text-xs dark:bg-white/10">
                <p className="font-medium text-amber-700 dark:text-amber-400">{state.result.label}</p>
                <ul className="mt-1 list-inside list-disc">
                  {state.result.sub_queries.map((sq) => (
                    <li key={sq.prompt_id}>{sq.prompt}</li>
                  ))}
                </ul>
                <p className="mt-1 text-[var(--chart-text-secondary)]">
                  Fan-out coverage:{" "}
                  <span className="font-mono">
                    {state.result.fan_out_coverage.rate !== null ? `${Math.round(state.result.fan_out_coverage.rate * 100)}%` : "N/A"}
                  </span>{" "}
                  ({state.result.fan_out_coverage.numerator}/{state.result.fan_out_coverage.denominator} sub-queries mention {targetBrand})
                </p>
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
