import type { AIResponse, PipelineState } from "@/lib/pipeline-types";

export function providerLabel(source: string) {
  const labels: Record<string, string> = {
    aerolink_openai: "OpenAI via AeroLink",
    aerolink_anthropic: "Claude via AeroLink",
    live_openai: "OpenAI",
    live_anthropic: "Claude",
    live_gemini: "Gemini",
    web_evidence: "AiVisora · sourced answer",
    openai_search: "OpenAI web search",
    demo: "Sample data",
    openrouter_free: "OpenRouter",
    groq_free: "Groq",
  };
  return labels[source] ?? source.replaceAll("_", " ");
}

function usable(response: AIResponse) {
  return response.success && Boolean(response.answer?.trim());
}

function mentions(response: AIResponse, brand: string) {
  return response.brand_mentions?.some((mention) => mention.brand_name === brand && mention.mentioned);
}

function describeFailure(error: string | null) {
  if (!error) return "The provider returned no usable answer.";
  if (/\b429\b|RESOURCE_EXHAUSTED/i.test(error)) return "The provider’s rate limit or quota was reached.";
  if (/\b401\b|invalid_api_key/i.test(error)) return "The provider rejected the API key.";
  if (/\b403\b|PERMISSION_DENIED/i.test(error)) return "The provider denied access to this model or request.";
  if (/\b402\b/i.test(error)) return "The provider reported insufficient credits.";
  if (/\b404\b/i.test(error)) return "The configured model or endpoint was unavailable.";
  if (/timeout|timed out/i.test(error)) return "The provider took too long to respond.";
  if (/empty or content-free response/i.test(error)) return "The provider replied with no answer text.";
  if (/\b5\d\d\b|UNAVAILABLE/i.test(error)) return "The provider reported a server error.";
  return "The provider returned no usable answer.";
}

export default function TrackCharts({ state }: { state: PipelineState }) {
  const responses = state.analyzed_responses ?? [];
  const answers = responses.filter(usable);
  const branded = new Set(state.branded_prompt_ids ?? []);
  const discovery = answers.filter((response) => !branded.has(response.prompt_id));
  const { target_brand: target } = state;
  const brandRows = [target, ...state.competitors.filter((brand) => brand !== target)]
    .map((brand) => ({ brand, count: discovery.filter((response) => mentions(response, brand)).length }))
    .sort((a, b) => b.count - a.count);
  const targetCount = brandRows.find((row) => row.brand === target)?.count ?? 0;
  const targetRecommendations = discovery.filter((response) =>
    response.brand_mentions?.some((mention) => mention.brand_name === target && mention.recommended === true)
  ).length;
  const sources = [...new Set(responses.map((response) => response.source_type))];

  return (
    <div className="space-y-7">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {[
          ["Discovery mentions", `${targetCount} / ${discovery.length}`],
          ["Discovery recommendations", `${targetRecommendations} / ${discovery.length}`],
          ["Usable answers", `${answers.length} / ${responses.length}`],
        ].map(([label, value]) => (
          <div key={label} className="report-panel p-4">
            <p className="text-sm text-[var(--chart-text-secondary)]">{label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
          </div>
        ))}
      </div>

      <div className="report-panel p-5">
        <h3 className="text-base font-semibold">Brands mentioned in discovery answers</h3>
        <p className="mt-1 text-sm text-[var(--chart-text-secondary)]">Each answer can mention several brands. These questions leave out the brands being compared.</p>
        {discovery.length > 0 && (
          <ul className="mt-4 space-y-3">
            {brandRows.map(({ brand, count }) => {
              const rate = Math.round(count / discovery.length * 100);
              return <li key={brand}>
                <div className="flex justify-between gap-4 text-sm">
                  <span className={brand === target ? "font-semibold" : undefined}>{brand}{brand === target && " (your brand)"}</span>
                  <span className="shrink-0 tabular-nums">{count}/{discovery.length} · {rate}%</span>
                </div>
                <div aria-hidden="true" className="mt-1 h-2 rounded-full bg-black/5 dark:bg-white/10">
                  <div className={`h-full rounded-full ${brand === target ? "bg-accent" : "bg-[var(--series-1)]"}`} style={{ width: `${rate}%` }} />
                </div>
              </li>;
            })}
          </ul>
        )}
        {!state.competitors.length && <p className="mt-4 text-sm">No competitors could be confirmed from the answers.</p>}
      </div>

      <div className="overflow-x-auto report-panel p-5">
        <h3 className="mb-3 text-base font-semibold">Answer Coverage</h3>
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-[var(--chart-grid)]">
            <th className="p-2">Provider</th><th className="p-2">Answers received</th><th className="p-2">{target} mentions in discovery</th>
          </tr></thead>
          <tbody>{sources.map((source) => {
            const attempts = responses.filter((response) => response.source_type === source);
            const received = attempts.filter(usable);
            const subset = discovery.filter((response) => response.source_type === source);
            const failures = attempts.filter((response) => !usable(response));
            return <tr key={source} className="align-top">
              <th scope="row" className="p-2 font-medium">{providerLabel(source)}</th>
              <td className="p-2">
                {received.length}/{attempts.length}
                {failures.length > 0 && <ul className="mt-1 text-xs text-[var(--chart-text-secondary)]">
                  {[...new Set(failures.map((response) => describeFailure(response.error_message)))].map((reason) =>
                    <li key={reason}>{reason}</li>
                  )}
                </ul>}
              </td>
              <td className="p-2">{subset.length ? `${subset.filter((response) => mentions(response, target)).length}/${subset.length}` : "No discovery answers"}</td>
            </tr>;
          })}</tbody>
        </table>
        {answers.length < responses.length && <p className="mt-3 text-xs text-[var(--chart-text-secondary)]">Missing responses lower coverage. Mention rates use only answers received.</p>}
      </div>
    </div>
  );
}
