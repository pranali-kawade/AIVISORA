import type { components } from "./api-types";
import type { Citation, DraftedContent, FanOutResult, PipelineEvent, PipelineState, VisibilityMetrics } from "./pipeline-types";

export type AuditRequest = components["schemas"]["AuditRequest"];
type QuestionProvenanceSchema = components["schemas"]["QuestionProvenance"];
export type QuestionProvenance = Omit<QuestionProvenanceSchema, "origin" | "reason"> & Partial<Pick<QuestionProvenanceSchema, "origin" | "reason">>;
export type ProjectInput = Omit<components["schemas"]["ProjectInput"], "question_sources"> & {
  question_sources?: Record<string, QuestionProvenance>;
};
export type FanOutRequest = components["schemas"]["FanOutRequest"];
export type DraftContentRequest = components["schemas"]["DraftContentRequest"];

/** `GET /providers` returns a plain dict (no declared response_model), so
 * this is hand-written rather than generated -- matches api/main.py's
 * `providers()` body field-for-field. */
export interface ProvidersResponse {
  openai_configured: boolean;
  openai_search_configured: boolean;
  aerolink_openai_configured: boolean;
  aerolink_anthropic_configured: boolean;
  anthropic_configured: boolean;
  gemini_configured: boolean;
  firecrawl_configured: boolean;
  any_ai_provider_configured: boolean;
}

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

async function readErrorDetail(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (body && typeof body.detail === "string") return body.detail;
  } catch {
    // fall through to the generic message below
  }
  return `Request failed with status ${response.status}`;
}

export async function getProviders(): Promise<ProvidersResponse> {
  const response = await fetch(`${API_BASE_URL}/providers`);
  if (!response.ok) throw new Error(await readErrorDetail(response));
  return response.json();
}

/**
 * Consumes `POST /audits/stream`'s `text/event-stream` body. `EventSource`
 * cannot be used here -- it only supports GET requests, and this endpoint
 * needs a JSON body -- so this reads the response stream directly and
 * parses the same "event: <stage>\ndata: <json>\n\n" framing by hand.
 */
export async function streamAudit(
  request: AuditRequest | null,
  onEvent: (event: PipelineEvent) => void,
  signal?: AbortSignal,
  projectId?: string,
): Promise<{ status: "completed" | "partial" | "failed"; message?: string | null }> {
  const path = projectId ? `/projects/${encodeURIComponent(projectId)}/runs` : "/audits/stream";
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: request ? JSON.stringify(request) : undefined,
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error(await readErrorDetail(response));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const rawEvent = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const dataLine = rawEvent.split("\n").find((line) => line.startsWith("data: "));
        if (dataLine) {
          const payload = JSON.parse(dataLine.slice("data: ".length));
          if (rawEvent.startsWith("event: done\n")) return payload;
          onEvent(payload as PipelineEvent);
        }
        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
  throw new Error("The audit connection closed before a final status arrived.");
}

export async function runFanOut(request: FanOutRequest): Promise<FanOutResult> {
  const response = await fetch(`${API_BASE_URL}/fan-out`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new Error(await readErrorDetail(response));
  return response.json();
}

export async function draftContent(request: DraftContentRequest): Promise<DraftedContent> {
  const response = await fetch(`${API_BASE_URL}/optimize/draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new Error(await readErrorDetail(response));
  return response.json();
}


export type Project = ProjectInput & { id: string; next_run: string | null };
export type ProjectSummary = Pick<Project, "id" | "name" | "next_run">;
export interface MatchedComparison {
  before_at: string;
  after_at: string;
  matched: number;
  before_only: number;
  after_only: number;
  before_attempts: number;
  after_attempts: number;
  before_usable: number;
  after_usable: number;
  rows: {
    prompt: string;
    source_type: string;
    model_name: string;
    before: { answer: string; citations: Citation[] };
    after: { answer: string; citations: Citation[] };
  }[];
}

export interface ProjectDetail {
  project: Project;
  result: PipelineState | null;
  matched_comparison?: MatchedComparison | null;
  runs: { id: number; created: string; status: "completed" | "partial" | "failed"; message: string | null }[];
  changes: { action: string; note: string; created: string }[];
  comparison: {
    baseline_at: string;
    latest_at: string;
    followed_change: { action: string; note: string; created: string } | null;
    baseline_visibility: Record<"discovery" | "branded", VisibilityMetrics> | null;
    discovery_mention_delta: number | null;
  } | null;
}

async function projectRequest<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    cache: "no-store",
    ...(body === undefined ? {} : {
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
  });
  if (!response.ok) throw new Error(await readErrorDetail(response));
  return response.json();
}

export function listProjects() {
  return projectRequest<ProjectSummary[]>("/projects");
}

export function getProject(id: string) {
  return projectRequest<ProjectDetail>(`/projects/${encodeURIComponent(id)}`);
}

export function saveProject(input: ProjectInput, id?: string) {
  return projectRequest<Project>(id ? `/projects/${encodeURIComponent(id)}` : "/projects", id ? "PUT" : "POST", input);
}

export function logChange(id: string, action: string, note: string) {
  return projectRequest<{ saved: boolean }>(`/projects/${encodeURIComponent(id)}/changes`, "POST", { action, note });
}

export function getNoiseBenchmark() {
  return projectRequest<ProjectInput>("/benchmarks/noise");
}
