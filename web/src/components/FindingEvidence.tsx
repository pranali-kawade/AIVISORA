import type { GapCategory, PipelineState } from "@/lib/pipeline-types";

interface Props {
  category: GapCategory;
  competitor: string | null;
  state: PipelineState;
}

export default function FindingEvidence({ category, competitor, state }: Props) {
  const responses = state.attribution_results?.responses.filter((response) => {
    if (!response.usable) return false;
    if (competitor) return response.citations.some((citation) => citation.competitor_brand === competitor);
    if (category === "CITATION_GAP") {
      return response.target_mentioned && response.citation_state !== "unavailable"
        && (!response.cites_target || response.citations.some((citation) => citation.points_to === "competitor"));
    }
    if (category === "EVIDENCE_GAP") return response.target_mentioned;
    return category === "CONTENT_GAP";
  }) ?? [];
  const promptIds = [...new Set(responses.map((response) => response.prompt_id))];
  const citationUrls = [...new Set(responses.flatMap((response) =>
    response.citations.filter((citation) => competitor ? citation.competitor_brand === competitor : true)
      .flatMap((citation) => citation.url ? [citation.url] : []),
  ))];
  const targetPages = state.website_data ?? [];
  const rivalPages = competitor ? state.competitor_data?.[competitor] ?? [] : [];

  return (
    <details className="mt-2 text-xs text-[var(--chart-text-secondary)]">
      <summary className="cursor-pointer">Inspect sources and coverage</summary>
      <div className="mt-2 space-y-2">
        {promptIds.length > 0 && <ul className="space-y-1">
          {promptIds.map((id) => <li key={id}>
            <a className="text-accent underline" href={`#prompt-${id}`}>
              {state.prompts?.find((prompt) => prompt.prompt_id === id)?.prompt ?? id}
            </a>
          </li>)}
        </ul>}
        {citationUrls.length > 0 && <div>
          <p className="font-semibold">Cited pages</p>
          <ul className="break-all">{citationUrls.map((url) => <li key={url}>
            <a href={url} target="_blank" rel="noreferrer" className="text-accent underline">{url}</a>
          </li>)}</ul>
        </div>}
        <p><strong>Target pages checked</strong> · {targetPages.length || "No usable pages"}</p>
        {targetPages.map((page) => <p key={page.url} className="break-all">{page.url}</p>)}
        {competitor && <p><strong>{competitor} pages checked</strong> · {rivalPages.length || "No usable pages"}</p>}
        {rivalPages.map((page) => <p key={page.url} className="break-all">{page.url}</p>)}
      </div>
    </details>
  );
}
