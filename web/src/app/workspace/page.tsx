"use client";

import Link from "next/link";
import styles from "../home.module.css";
import { useEffect, useRef, useState } from "react";
import AuditForm from "@/components/AuditForm";
import QuestionComparison from "@/components/QuestionComparison";
import { BrandVisibilityMap, EvidenceOverview, VerifiedSiteCheck, WorkspaceSources } from "@/components/WorkspaceEvidence";
import ChangeForm from "@/components/ChangeForm";
import RunComparison from "@/components/RunComparison";
import TrackCharts from "@/components/TrackCharts";
import DiagnoseList from "@/components/DiagnoseList";
import OptimizeActions from "@/components/OptimizeActions";
import ProjectsPanel from "@/components/ProjectsPanel";
import PromptsPanel from "@/components/PromptsPanel";
import { getProviders, getProject, listProjects, logChange, streamAudit, type AuditRequest, type ProjectDetail, type ProjectInput, type ProjectSummary, type ProvidersResponse } from "@/lib/api";
import type { PipelineState } from "@/lib/pipeline-types";

const REPORT_VIEWS = [
  { id: "snapshot", label: "Overview", detail: "Where did your brand show up?" },
  { id: "questions", label: "Questions", detail: "What did each model say?" },
  { id: "sources", label: "Sources", detail: "Which sites were cited?" },
  { id: "checks", label: "Site Checks", detail: "What did your site confirm?" },
  { id: "fixes", label: "Actions", detail: "What should you change?" },
] as const;

const STAGE_LABELS: Record<string, string> = {
  generate_prompts: "Generate Prompts",
  collect_ai_responses: "Collect AI Responses",
  identify_competitors: "Find competitors in answers",
  analyze_responses: "Analyze Responses",
  visibility: "Measure Visibility",
  acquire_website_evidence: "Analyze Website",
  diagnose: "Diagnose Gaps",
  optimize: "Plan Actions",
};
const STAGE_ORDER = Object.keys(STAGE_LABELS);

export default function Workspace() {
  const [reportView, setReportView] = useState<"snapshot" | "questions" | "sources" | "checks" | "fixes">("snapshot");
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [collection, setCollection] = useState<{ collected: number; expected: number } | null>(null);
  const [completedStages, setCompletedStages] = useState<string[]>([]);
  const [state, setState] = useState<PipelineState | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [lastRequest, setLastRequest] = useState<AuditRequest | null>(null);
  const controller = useRef<AbortController | null>(null);
  const [status, setStatus] = useState<"completed" | "partial" | "failed" | "canceled" | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    listProjects().then(async (items) => {
      if (!active) return;
      setProjects(items);
      const requestedId = new URLSearchParams(window.location.search).get("project");
      const initial = requestedId ? items.find((item) => item.id === requestedId) : items.find((item) => item.name === "Noise");
      if (!initial) return;
      const detail = await getProject(initial.id);
      if (!active) return;
      setProject(detail);
      setState(detail.result);
      setStatus(detail.runs.find((run) => run.status !== "failed")?.status ?? null);
    }).catch((err) => { if (active) setRunError(String(err)); });
    getProviders()
      .then(setProviders)
      .catch((err) => { if (active) setRunError(err instanceof Error ? err.message : String(err)); });
    return () => { active = false; };
  }, []);

  const activeProjectId = project?.project.id;
  const activeRunId = project?.runs[0]?.id;
  useEffect(() => {
    if (!activeProjectId || submitting) return;
    let active = true;
    const timer = window.setInterval(() => {
      void getProject(activeProjectId).then((detail) => {
        if (!active || detail.runs[0]?.id === activeRunId) return;
        setProject(detail);
        if (detail.result) {
          setState(detail.result);
          setStatus(detail.runs.find((run) => run.status !== "failed")?.status ?? null);
        }
      }).catch(() => undefined);
    }, 60_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [activeProjectId, activeRunId, submitting]);

  async function openProject(id: string) {
    setReportView("snapshot");
    if (!id) {
      setState(null);
      setStatus(null);
      setProject(null);
      return;
    }
    try {
      const detail = await getProject(id);
      setProject(detail);
      setLastRequest(null);
      setState(detail.result);
      setCompletedStages([]);
      setStatus(detail.runs.find((run) => run.status !== "failed")?.status ?? null);
      setRunError(null);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleSubmit(request: AuditRequest | null, projectId?: string) {
    if (!projectId) {
      setProject(null);
      setLastRequest(request);
    }
    const run = new AbortController();
    controller.current = run;
    setStatus(null);
    setReportView("snapshot");
    setSubmitting(true);
    setRunError(null);
    setCompletedStages([]);
    setCollection(null);
    setState(null);
    try {
      const result = await streamAudit(request, (event) => {
        if (event.stage === "collection_progress") {
          setCollection(event);
          return;
        }
        setState(event.state);
        setCompletedStages((prev) => (prev.includes(event.stage) ? prev : [...prev, event.stage]));
      }, run.signal, projectId);
      setStatus(result.status);
      setRunError(result.message ?? null);
      if (projectId) setProject(await getProject(projectId));
    } catch (err) {
      setStatus(run.signal.aborted ? "canceled" : "failed");
      if (!run.signal.aborted) setRunError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const candidate: ProjectInput | null = state?.prompts?.length && lastRequest ? {
    name: state.target_brand,
    prompts: state.prompts.map((item) => item.prompt),
    question_sources: Object.fromEntries(state.prompts.map(({ prompt }) => [prompt, { kind: "model_generated" as const }])),
    weekly: false,
    demo: false,
    audit: lastRequest,
  } : null;
  const done = status === "completed" || status === "partial";

  return (
    <div className="workspace">
      <header className={styles.header}>
        <Link href="/" className={styles.wordmark} aria-label="AiVisOra home">AiVis<span>Ora</span></Link>
        <div className="flex flex-wrap items-center gap-3">
          {status && <p role="status" data-status={status} className="audit-status">Audit {status}</p>}
          {submitting && <button type="button" onClick={() => controller.current?.abort()} className="workspace-secondary">Cancel audit</button>}
        </div>
      </header>

      <main className="workspace-content" aria-label="AiVisOra workspace">
        <details className="workspace-settings">
          <summary><strong>Projects &amp; settings</strong><span>Switch projects or set up a new audit</span></summary>
          <div className="mt-4 space-y-4">
            <ProjectsPanel projects={projects} detail={project} candidate={!submitting && done ? candidate : null} busy={submitting}
              onSelect={openProject} onSave={async (id) => {
                setProjects(await listProjects());
                const saved = await getProject(id);
                setProject(saved);
                setState(saved.result);
                setStatus(saved.runs.find((run) => run.status !== "failed")?.status ?? null);
                setReportView("snapshot");
              }} onRun={(id) => void handleSubmit(null, id)} />

            <AuditForm providers={providers} submitting={submitting} onSubmit={(request) => void handleSubmit(request)} />

          </div>
        </details>

        {runError && (
          <p className="rounded-md bg-red-100 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
            {runError}
          </p>
        )}

        {submitting && (
          <section>
            <h2 className="mb-3 text-sm font-semibold text-[var(--chart-text-secondary)]">Audit progress</h2>
            <ol className="flex flex-col gap-1 text-sm">
              {STAGE_ORDER.map((stage) => (
                <li key={stage} className={completedStages.includes(stage) ? "text-[var(--foreground)]" : "text-[var(--chart-text-secondary)]"}>
                  {completedStages.includes(stage) ? "✓" : "…"} {STAGE_LABELS[stage]}
                  {stage === "collect_ai_responses" && collection && ` (${collection.collected}/${collection.expected})`}
                </li>
              ))}
            </ol>
          </section>
        )}

        {status === "failed" && state?.ai_responses && (
          <ul className="text-sm">
            {[...new Set(state.ai_responses.filter((response) => !response.success).map((response) => `${response.source_type}: ${response.error_message}`))].map((error) => <li key={error}>{error}</li>)}
          </ul>
        )}

        {(state?.visibility_results || project) && (
          <section className="space-y-5 min-w-0">
            <div className="report-hero">
            <div>
              <p className="report-kicker">Brand workspace</p>
              <h1 className="report-title">{state?.target_brand ?? project?.project.name}</h1>
              <p className="report-context">
                {state?.mode === "evidence" || project?.project.audit.mode === "evidence" ? "Website evidence · AI answers based on retrieved pages" : state?.mode === "search" ? "Web search observations" : state?.mode === "demo" ? "Sample data" : "Model recall benchmark"}
              </p>
            </div>
            {project && <button type="button" disabled={submitting} className="workspace-primary" onClick={() => void handleSubmit(null, project.project.id)}>
              {submitting ? "Running audit…" : "Run tracked questions"}
            </button>}
            </div>
            <nav aria-label="Audit report views" className="report-nav">
              {REPORT_VIEWS.map(({ id, label }) => (
                <button key={id} type="button" aria-pressed={reportView === id} onClick={() => setReportView(id)}
                  className="report-tab">
                  {label}
                </button>
              ))}
            </nav>
            {state?.visibility_results && <p className="report-view-intro">{REPORT_VIEWS.find((view) => view.id === reportView)?.detail}</p>}
            {!state?.visibility_results && !submitting && <p className="text-sm">Your questions are saved. Run them to create the first report.</p>}
            {state?.visibility_results && reportView === "snapshot" && <>
              {state.verified_edit && <div className="report-next">
                <div>
                  <p className="text-xs font-semibold text-accent">Recommended next step</p>
                  <p className="mt-1 font-semibold">{state.verified_edit.title}</p>
                </div>
                <button type="button" className="workspace-secondary" onClick={() => setReportView("fixes")}>Review page edit <span aria-hidden="true">↗</span></button>
              </div>}
              <BrandVisibilityMap state={state} onOpenQuestions={() => setReportView("questions")} />
              {state.mode === "evidence" ? <EvidenceOverview state={state} /> : <TrackCharts state={state} />}
              {project && <details className="report-panel report-disclosure">
                <summary>Compare with a previous run</summary>
                <RunComparison comparison={project.matched_comparison} />
              </details>}
            </>}
            {state?.visibility_results && reportView === "questions" && <QuestionComparison key={state.prompts?.map((prompt) => prompt.prompt).join("\n")} state={state} view="questions" />}
            {state?.visibility_results && reportView === "sources" && <WorkspaceSources state={state} />}
            {state?.visibility_results && reportView === "checks" && <>
              {state.case_study === "noise" ? <VerifiedSiteCheck state={state} /> : <DiagnoseList report={state.gap_results} state={state} />}
            </>}
            {state?.visibility_results && reportView === "fixes" && state.case_study === "noise" && (
              <section className="report-action">
                <h3 className="text-lg font-semibold">Proposed edit</h3>
                {state.verified_edit ? <>
                  <p className="mt-2 text-sm"><a href={state.verified_edit.url} target="_blank" rel="noreferrer" className="font-medium text-accent underline">{state.verified_edit.title}</a></p>
                  <p className="mt-2 text-sm">{state.verified_edit.placement}</p>
                  <div className="mt-4 grid gap-3 md:grid-cols-2">
                    <div className="report-panel p-4">
                      <h4 className="report-visual-label">Current source passage</h4>
                      <blockquote className="mt-2 text-sm leading-relaxed">{state.verified_edit.excerpt}</blockquote>
                    </div>
                    <div className="report-quote p-4">
                      <h4 className="report-visual-label">Proposed FAQ</h4>
                      <blockquote className="mt-2 text-sm leading-relaxed">{state.verified_edit.copy}</blockquote>
                    </div>
                  </div>
                  <p className="mt-3 text-sm text-[var(--chart-text-secondary)]">Rerun the tracked question after publishing. This workspace records recommendations and does not publish to Noise’s website.</p>
                  <button type="button" onClick={() => setReportView("checks")} className="mt-3 text-sm font-medium text-accent underline">Read the verified passage</button>
                  {project && <ChangeForm onRecord={async (note) => {
                    await logChange(project.project.id, "Clarify the Bluetooth calling requirement", note);
                    setProject(await getProject(project.project.id));
                  }} />}
                </> : <p className="mt-2 text-sm">This run did not verify a support-page edit. Open Site Checks to see what evidence was available.</p>}
              </section>
            )}
            {state?.visibility_results && reportView === "fixes" && state.case_study !== "noise" && <QuestionComparison state={state} view="fixes" />}
          </section>
        )}

        {done && state && state.case_study !== "noise" && reportView === "fixes" && (
          <>
            {!state.website_data?.some((page) => page.content_present) && (
              <p className="rounded-xl border border-[var(--chart-grid)] p-5 text-sm">
                {state.website ? "No usable site pages were retrieved for website findings." : "Add your website to an audit to get page-level findings and recommended edits."}
              </p>
            )}
            {!!state.website_data?.some((page) => page.content_present) && <>
            <section className="border-t border-black/10 pt-8 dark:border-white/10">
              <details>
                <summary className="cursor-pointer text-lg font-semibold">Website findings</summary>
                <div className="mt-3"><DiagnoseList report={state.gap_results} state={state} /></div>
              </details>
              <details className="mt-4 text-sm">
                <summary>Website evidence coverage</summary>
                {Object.entries({ [state.target_brand]: state.website, ...Object.fromEntries(state.competitors.map((brand) => [brand, state.competitor_sites[brand]])) }).map(([brand, url]) => {
                  const pages = brand === state.target_brand ? state.website_data : state.competitor_data?.[brand];
                  return <div key={brand} className="mt-2">
                    <p>{brand} · {pages?.length ?? 0} pages checked · {url || "Website unavailable for this comparison"}</p>
                    {pages?.map((page) => <p key={page.url}>{page.url}</p>)}
                  </div>;
                })}
              </details>
            </section>

            <section className="border-t border-black/10 pt-8 dark:border-white/10">
              <h2 className="mb-4 text-lg font-semibold">Recommended changes</h2>
              <OptimizeActions
                plan={state.action_plan}
                targetPages={state.website_data ?? []}
                state={state}
                allowDraft={state.mode !== "demo" && !!providers?.any_ai_provider_configured}
                onRecordChange={project ? async (action, note) => {
                  await logChange(project.project.id, action, note);
                  setProject(await getProject(project.project.id));
                } : undefined}
              />
            </section>
            </>}
          </>
        )}
        {done && state && reportView === "questions" && (
          <>
            <details className="report-panel p-5">
              <summary className="cursor-pointer font-semibold">Prompts and original answers</summary>
              <div className="mt-4">
                <PromptsPanel
                  prompts={state.prompts ?? []}
                  responses={state.analyzed_responses ?? state.ai_responses ?? []}
                  targetBrand={state.target_brand}
                  brandedPromptIds={state.branded_prompt_ids ?? []}
                  enableFanOut={state.mode !== "demo" && !!providers?.any_ai_provider_configured}
                />
              </div>
            </details>
          </>
        )}
      </main>
    </div>
  );
}
