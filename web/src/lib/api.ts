import type { components } from "./api-types";
import type { DraftedContent, FanOutResult, PipelineEvent } from "./pipeline-types";

export type AuditRequest = components["schemas"]["AuditRequest"];
export type FanOutRequest = components["schemas"]["FanOutRequest"];
export type DraftContentRequest = components["schemas"]["DraftContentRequest"];

/** `GET /providers` returns a plain dict (no declared response_model), so
 * this is hand-written rather than generated -- matches api/main.py's
 * `providers()` body field-for-field. */
export interface ProvidersResponse {
  gemini_configured: boolean;
  openrouter_configured: boolean;
  groq_configured: boolean;
  firecrawl_configured: boolean;
  any_ai_provider_configured: boolean;
}

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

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
  request: AuditRequest,
  onEvent: (event: PipelineEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/audits/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error(await readErrorDetail(response));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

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
        const payload = dataLine.slice("data: ".length);
        if (payload !== "{}") {
          onEvent(JSON.parse(payload) as PipelineEvent);
        }
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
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
