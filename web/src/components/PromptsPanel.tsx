"use client";

import { useState } from "react";
import { runFanOut } from "@/lib/api";
import type { AIResponse, FanOutResult, PromptItem } from "@/lib/pipeline-types";

function sourceLabel(sourceType: string): string {
  const value = sourceType.toLowerCase();
  if (value.includes("gemini")) return "Gemini";
  if (value.includes("openrouter")) return "OpenRouter";
  if (value.includes("groq")) return "Groq";
  if (value.includes("aio") || value.includes("overview")) return "Google AI Overview — Observed Data";
  if (value.includes("mock")) return "Mock";
  return value.replace(/_/g, " ");
}

interface PromptsPanelProps {
  prompts: PromptItem[];
  responses: AIResponse[];
  targetBrand: string;
}

export default function PromptsPanel({ prompts, responses, targetBrand }: PromptsPanelProps) {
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
    <ul className="flex flex-col gap-3">
      {prompts.map((prompt) => {
        const promptResponses = responses.filter((r) => r.prompt_id === prompt.prompt_id);
        const state = fanOut[prompt.prompt_id];
        return (
          <li key={prompt.prompt_id} className="rounded-lg border border-black/10 p-3 dark:border-white/15">
            <p className="text-sm font-medium">{prompt.prompt}</p>
            {prompt.intent && <p className="text-xs text-[var(--chart-text-secondary)]">Intent: {prompt.intent}</p>}

            {promptResponses.length > 0 && (
              <ul className="mt-2 flex flex-col gap-1">
                {promptResponses.map((response, i) => (
                  <li key={i} className="text-xs">
                    <span className="font-medium">{sourceLabel(response.source_type)}: </span>
                    <span className="text-[var(--chart-text-secondary)]">
                      {(response.answer ?? response.error_message ?? "—").slice(0, 200)}
                    </span>
                  </li>
                ))}
              </ul>
            )}

            <button
              onClick={() => handleFanOut(prompt)}
              disabled={state?.loading}
              className="mt-2 rounded-md border border-[var(--series-1)] px-3 py-1 text-xs font-medium text-[var(--series-1)] disabled:opacity-50"
            >
              {state?.loading ? "Running fan-out…" : "Run query fan-out (simulated, opt-in)"}
            </button>

            {state?.error && <p className="mt-1 text-xs text-red-600">{state.error}</p>}
            {state?.result && (
              <div className="mt-2 rounded-md bg-black/5 p-2 text-xs dark:bg-white/10">
                <p className="font-medium text-amber-700 dark:text-amber-400">{state.result.label}</p>
                <ul className="mt-1 list-inside list-disc">
                  {state.result.sub_queries.map((sq) => (
                    <li key={sq.prompt_id}>{sq.prompt}</li>
                  ))}
                </ul>
                <p className="mt-1 text-[var(--chart-text-secondary)]">
                  Fan-Out Coverage: {state.result.fan_out_coverage.rate !== null ? `${Math.round(state.result.fan_out_coverage.rate * 100)}%` : "N/A"} (
                  {state.result.fan_out_coverage.numerator}/{state.result.fan_out_coverage.denominator} sub-queries mention {targetBrand})
                </p>
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
