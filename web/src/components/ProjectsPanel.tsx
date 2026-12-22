"use client";

import { useState } from "react";
import { getNoiseBenchmark, saveProject, type QuestionProvenance, type ProjectDetail, type ProjectInput, type ProjectSummary } from "@/lib/api";

interface Props {
  projects: ProjectSummary[];
  detail: ProjectDetail | null;
  candidate: ProjectInput | null;
  busy: boolean;
  onSelect: (id: string) => Promise<void>;
  onSave: (id: string) => Promise<void>;
  onRun: (id: string) => void;
}

const sourceLabels = {
  search_result: "Search-result topic",
  published_question: "Published question",
  brand_documentation: "Brand documentation",
  model_generated: "Model-generated",
  manual: "Manually added",
} satisfies Record<QuestionProvenance["kind"], string>;

const button = "border px-3 py-2 text-sm disabled:opacity-50";

function ProjectEditor({ initial, id, onSaved }: { initial: ProjectInput; id?: string; onSaved: (id: string) => Promise<void> }) {
  const [name, setName] = useState(initial.name);
  const [prompts, setPrompts] = useState(initial.prompts.join("\n"));
  const [sources, setSources] = useState(initial.question_sources ?? {});
  const questions = [...new Set(prompts.split("\n").map((line) => line.trim()).filter(Boolean))];
  const [weekly, setWeekly] = useState(initial.weekly);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const incomplete = questions.find((question) => {
      const source = sources[question];
      return source && ["search_result", "published_question", "brand_documentation"].includes(source.kind)
        && (!source.url?.trim() || !source.origin?.trim() || !source.reason?.trim());
    });
    if (incomplete) {
      setError(`Add a source URL, original wording, and reason for: ${incomplete}`);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const question_sources = Object.fromEntries(questions.map((question) => [
        question, sources[question]?.url ? sources[question] : { ...sources[question], kind: sources[question]?.kind ?? "manual", url: null },
      ]));
      const project = await saveProject({
        ...initial, name, prompts: prompts.split("\n").map((line) => line.trim()).filter(Boolean), question_sources, weekly,
      }, id);
      await onSaved(project.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="mt-3 flex flex-col gap-3 text-sm" onSubmit={submit}>
      <label className="flex flex-col gap-1">
        Project name
        <input required maxLength={150} className="border px-3 py-2" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="flex flex-col gap-1">
        Tracking prompts (one per line)
        <textarea required rows={4} readOnly={initial.demo} className="border px-3 py-2" value={prompts} onChange={(e) => setPrompts(e.target.value)} />
      </label>
      <div className="space-y-2">
        <p className="font-semibold">Why these questions?</p>
        <p>Review each question before saving. When you change the wording, review or add its source again.</p>
        {questions.map((question) => {
          const source = sources[question] ?? { kind: "manual" as const };
          const hasEvidence = source.kind === "search_result" || source.kind === "published_question" || source.kind === "brand_documentation";
          function update(patch: Partial<QuestionProvenance>) {
            setSources((previous) => ({ ...previous, [question]: { ...source, ...patch } }));
          }
          return (
            <details key={question} className="report-panel p-3">
              <summary className="cursor-pointer">{question} <span className="report-signal">{sourceLabels[source.kind]}</span></summary>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label className="grid gap-1">Origin type
                  <select className="border p-2" value={source.kind} onChange={(event) => update({ kind: event.target.value as QuestionProvenance["kind"] })}>
                    {Object.entries(sourceLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                <label className="grid gap-1">Buyer intent
                  <select className="border p-2" value={source.intent ?? ""} onChange={(event) => update({ intent: (event.target.value || null) as QuestionProvenance["intent"] })}>
                    <option value="">Unspecified</option><option value="discovery">Discovery</option><option value="comparison">Comparison</option><option value="support">Product support</option>
                  </select>
                </label>
                {hasEvidence && <>
                  <label className="grid gap-1 sm:col-span-2">Source URL
                    <input type="url" className="border p-2" value={source.url ?? ""} onChange={(event) => update({ url: event.target.value })} />
                  </label>
                  <label className="grid gap-1 sm:col-span-2">Original title or question
                    <input className="border p-2" maxLength={400} value={source.origin ?? ""} onChange={(event) => update({ origin: event.target.value })} />
                  </label>
                </>}
                <label className="grid gap-1 sm:col-span-2">Why it belongs in the benchmark
                  <input className="border p-2" maxLength={600} value={source.reason ?? ""} onChange={(event) => update({ reason: event.target.value })} />
                </label>
              </div>
            </details>
          );
        })}
      </div>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={weekly} onChange={(e) => setWeekly(e.target.checked)} />
        Run weekly while the backend is running
      </label>
      {error && <p role="alert" className="text-red-600">{error}</p>}
      <button className={`${button} self-start`} disabled={saving}>{saving ? "Saving…" : id ? "Save changes" : "Approve questions & save project"}</button>
    </form>
  );
}

export default function ProjectsPanel({ projects, detail, candidate, busy, onSelect, onSave, onRun }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<ProjectInput | null>(null);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [loadingDraft, setLoadingDraft] = useState(false);
  const current = detail?.project;

  async function reviewBenchmark() {
    setDraftError(null);
    setLoadingDraft(true);
    try {
      setDraft(await getNoiseBenchmark());
      setEditing(false);
    } catch (error) {
      setDraftError(error instanceof Error ? error.message : String(error));
    } finally {
      setLoadingDraft(false);
    }
  }
  const comparison = detail?.comparison;

  return (
    <section className="border border-black/15 p-5 dark:border-white/20">
      <h2 className="mb-3 text-lg font-semibold">Saved projects</h2>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          Project
          <select className="border px-2 py-1" disabled={busy} value={current?.id ?? ""}
            onChange={(e) => { setEditing(false); void onSelect(e.target.value); }}>
            <option value="">Choose a project</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
        </label>
        {current && !current.demo && <button className={button} disabled={busy} onClick={() => onRun(current.id)}>Rerun saved prompts</button>}
        {current && !current.demo && <button className={button} disabled={busy} onClick={() => setEditing(!editing)}>{editing ? "Close editor" : "Edit project"}</button>}
      </div>

      <button type="button" className={`${button} mt-3`} disabled={busy || loadingDraft} onClick={() => void reviewBenchmark()}>
        {loadingDraft ? "Loading…" : "Review the Noise benchmark"}
      </button>
      {draftError && <p role="alert" className="mt-2 text-sm">{draftError}</p>}
      {draft && (
        <section className="report-panel mt-4 p-4">
          <h3>Noise benchmark draft · India</h3>
          <p className="mt-1 text-sm">Public search results, a published FAQ, and brand documentation informed this set. The sources establish relevance, and no search volumes are assigned. Saving creates a separate project.</p>
          <ProjectEditor initial={draft} onSaved={async (id) => { await onSave(id); setDraft(null); }} />
          <button type="button" className={`${button} mt-3`} onClick={() => setDraft(null)}>Close draft</button>
        </section>
      )}

      {current?.question_sources && Object.keys(current.question_sources).length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer">Approved benchmark questions</summary>
          <ol className="mt-2 space-y-3">
            {current.prompts.map((question) => {
              const source = current.question_sources?.[question];
              return <li key={question}>
                <p className="font-medium">{question}</p>
                {source && <p>{sourceLabels[source.kind]}{source.intent && ` · ${source.intent}`}{source.url && <> · <a className="text-accent underline" href={source.url} target="_blank" rel="noreferrer">Source</a></>}</p>}
              </li>;
            })}
          </ol>
        </details>
      )}

      {current?.next_run && !current.demo && <p className="mt-3 text-sm">Next weekly run · {new Date(current.next_run).toLocaleString()}</p>}

      {editing && current && <ProjectEditor key={current.id} initial={current} id={current.id}
        onSaved={async (id) => { await onSave(id); setEditing(false); }} />}

      {!current && candidate && (
        <details className="mt-4">
          <summary className="cursor-pointer text-sm">Save this prompt set as a project</summary>
          <ProjectEditor key={JSON.stringify(candidate)} initial={candidate} onSaved={onSave} />
        </details>
      )}

      {detail && (
        <div className="mt-4 space-y-3 text-sm">
          {comparison?.discovery_mention_delta != null && (
            <p role="status">
              Discovery mention rate {comparison.discovery_mention_delta > 0 ? "rose" : comparison.discovery_mention_delta < 0 ? "fell" : "was unchanged"}
              {comparison.discovery_mention_delta !== 0 && ` by ${Math.abs(comparison.discovery_mention_delta)} percentage points`}
              { ` vs. ${new Date(comparison.baseline_at).toLocaleDateString()} on the same prompt set and sources.`}
            </p>
          )}
          {comparison?.followed_change && (
            <p>Compared with the last matching run before {comparison.followed_change.action} was recorded.</p>
          )}
          {detail.runs.length > 0 && (
            <details>
              <summary className="cursor-pointer">Run history</summary>
              <ul className="mt-2 space-y-1">
                {detail.runs.map((run) => <li key={run.id}>{new Date(run.created).toLocaleString()} · {run.status}{run.message && ` · ${run.message}`}</li>)}
              </ul>
            </details>
          )}
          {detail.changes.length > 0 && (
            <details>
              <summary className="cursor-pointer">Recorded changes</summary>
              <ul className="mt-2 space-y-1">
                {detail.changes.map((change, index) => (
                  <li key={index}>{new Date(change.created).toLocaleDateString()} · {change.action} · {change.note}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
