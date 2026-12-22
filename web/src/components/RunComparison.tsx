import type { MatchedComparison } from "@/lib/api";
import { providerLabel } from "./TrackCharts";

export default function RunComparison({ comparison }: { comparison?: MatchedComparison | null }) {
  return (
    <section className="space-y-3 report-panel p-5">
      <h3 className="text-lg font-semibold">Before and after</h3>
      {!comparison ? <p className="text-sm">Run the same tracked questions again to compare answers.</p> : <>
        <div className="grid gap-3 sm:grid-cols-3">
          <p className="text-sm">Matched answers <strong className="block text-xl tabular-nums">{comparison.matched}</strong></p>
          <p className="text-sm">Before coverage <strong className="block text-xl tabular-nums">{comparison.before_usable}/{comparison.before_attempts}</strong></p>
          <p className="text-sm">After coverage <strong className="block text-xl tabular-nums">{comparison.after_usable}/{comparison.after_attempts}</strong></p>
        </div>
        <p className="text-sm text-[var(--chart-text-secondary)]">
          A match requires the same question, source, model and location, with a usable answer in both runs.
          {Boolean(comparison.before_only || comparison.after_only) && ` Excluded: ${comparison.before_only} before-only and ${comparison.after_only} after-only answers.`}
        </p>
        {!comparison.matched && <p className="text-sm">No answers share the same measurement setup across these runs.</p>}
        {comparison.rows.map((row, index) => (
          <details key={index} className="border border-[var(--chart-grid)] p-3">
            <summary className="cursor-pointer text-sm font-semibold">{row.prompt}</summary>
            <p className="mt-2 text-xs text-[var(--chart-text-secondary)]">{providerLabel(row.source_type)} · {row.model_name}</p>
            <div className="mt-3 grid gap-4 md:grid-cols-2">
              {([["Before", comparison.before_at, row.before], ["After", comparison.after_at, row.after]] as const).map(([label, timestamp, value]) => (
                <div key={label} className="space-y-2 border border-[var(--chart-grid)] p-3 text-sm">
                  <h4 className="font-semibold">{label} <span className="ml-1 text-xs font-normal">{new Date(timestamp).toLocaleString()}</span></h4>
                  <p className="whitespace-pre-wrap">{value.answer}</p>
                  {value.citations.length > 0 && <ul className="space-y-1">
                    {value.citations.map((citation, citationIndex) => citation.url && (
                      <li key={citationIndex}><a href={citation.url} target="_blank" rel="noreferrer" className="break-words text-accent underline">{citation.title || citation.domain || citation.url}</a></li>
                    ))}
                  </ul>}
                </div>
              ))}
            </div>
          </details>
        ))}
      </>}
    </section>
  );
}
