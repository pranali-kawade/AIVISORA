"use client";

import { useEffect, useState } from "react";
import AuditForm from "@/components/AuditForm";
import TrackCharts from "@/components/TrackCharts";
import DiagnoseList from "@/components/DiagnoseList";
import OptimizeActions from "@/components/OptimizeActions";
import PromptsPanel from "@/components/PromptsPanel";
import { getProviders, streamAudit, type AuditRequest, type ProvidersResponse } from "@/lib/api";
import type { PipelineState } from "@/lib/pipeline-types";

const STAGE_LABELS: Record<string, string> = {
  generate_prompts: "Generate Prompts",
  collect_ai_responses: "Collect AI Responses",
  analyze_responses: "Analyze Responses",
  visibility: "Measure Visibility",
  acquire_website_evidence: "Analyze Website",
  diagnose: "Diagnose Gaps",
  optimize: "Plan Actions",
};
const STAGE_ORDER = Object.keys(STAGE_LABELS);

export default function Home() {
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [completedStages, setCompletedStages] = useState<string[]>([]);
  const [state, setState] = useState<PipelineState | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  useEffect(() => {
    getProviders()
      .then(setProviders)
      .catch((err) => setRunError(err instanceof Error ? err.message : String(err)));
  }, []);

  async function handleSubmit(request: AuditRequest) {
    setSubmitting(true);
    setRunError(null);
    setCompletedStages([]);
    setState(null);
    try {
      await streamAudit(request, (event) => {
        setState(event.state);
        setCompletedStages((prev) => (prev.includes(event.stage) ? prev : [...prev, event.stage]));
      });
    } catch (err) {
      setRunError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const done = state !== null;

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-8 px-4 py-10">
      <header>
        <h1 className="text-2xl font-bold text-[#800020]">AEO Radar</h1>
        <p className="text-sm text-[var(--chart-text-secondary)]">
          Mapping how brands are seen, cited, and recommended across AI search.
        </p>
      </header>

      <AuditForm providers={providers} submitting={submitting} onSubmit={handleSubmit} />

      {runError && (
        <p className="rounded-md bg-red-100 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
          {runError}
        </p>
      )}

      {(submitting || completedStages.length > 0) && (
        <section className="rounded-xl border border-black/10 p-6 dark:border-white/15">
          <h2 className="mb-3 text-lg font-semibold">Working</h2>
          <ol className="flex flex-col gap-1 text-sm">
            {STAGE_ORDER.map((stage) => (
              <li key={stage} className={completedStages.includes(stage) ? "text-[var(--foreground)]" : "text-[var(--chart-text-secondary)]"}>
                {completedStages.includes(stage) ? "✓" : "…"} {STAGE_LABELS[stage]}
              </li>
            ))}
          </ol>
        </section>
      )}

      {done && state && (
        <>
          <section className="rounded-xl border border-black/10 p-6 dark:border-white/15">
            <h2 className="mb-4 text-lg font-semibold">Prompts &amp; AI Responses</h2>
            <PromptsPanel
              prompts={state.prompts ?? []}
              responses={state.ai_responses ?? []}
              targetBrand={state.target_brand}
            />
          </section>

          <section className="rounded-xl border border-black/10 p-6 dark:border-white/15">
            <h2 className="mb-4 text-lg font-semibold">TRACK</h2>
            <TrackCharts metrics={state.visibility_results} />
          </section>

          <section className="rounded-xl border border-black/10 p-6 dark:border-white/15">
            <h2 className="mb-4 text-lg font-semibold">DIAGNOSE</h2>
            <DiagnoseList report={state.gap_results} />
          </section>

          <section className="rounded-xl border border-black/10 p-6 dark:border-white/15">
            <h2 className="mb-4 text-lg font-semibold">OPTIMIZE</h2>
            <OptimizeActions
              plan={state.action_plan}
              targetPages={state.website_data ?? []}
              competitorPages={state.competitor_data ?? {}}
            />
          </section>
        </>
      )}
    </div>
  );
}
