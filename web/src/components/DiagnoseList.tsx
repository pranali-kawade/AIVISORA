import FindingEvidence from "./FindingEvidence";
import type { GapReport, PipelineState } from "@/lib/pipeline-types";

function sentenceCase(value: string): string {
  const lower = value.replace(/_/g, " ").toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

function methodLabel(method: string): string {
  return method === "llm_grounded" ? "LLM-identified" : "Deterministic";
}

export default function DiagnoseList({ report, state }: { report: GapReport | null | undefined; state: PipelineState }) {
  if (!report || report.findings.length === 0) {
    return <p className="text-sm text-[var(--chart-text-secondary)]">No gap findings are available for this audit.</p>;
  }

  return (
    <ul className="flex flex-col divide-y divide-black/10 dark:divide-white/10">
      {report.findings.map((finding, index) => (
        <li key={index} className="py-3 first:pt-0 last:pb-0">
          <details>
          <summary className="cursor-pointer space-x-3">
            <span className="font-medium">{sentenceCase(finding.category)}</span>
            <span className="font-mono text-xs text-[var(--chart-text-secondary)]">{sentenceCase(finding.status)}</span>
            <span className="font-mono text-xs text-[var(--chart-text-secondary)]">{methodLabel(finding.detection_method)}</span>
            {finding.competitor && (
              <span className="text-xs text-[var(--chart-text-secondary)]">vs. {finding.competitor}</span>
            )}
          </summary>
          <p className="mt-1 text-sm text-[var(--chart-text-secondary)]">{finding.summary}</p>
          {finding.evidence.length > 0 && (
            <p className="mt-1 text-xs text-[var(--chart-text-secondary)]">
              Evidence: {finding.evidence.join(", ")}
            </p>
          )}
          <FindingEvidence category={finding.category} competitor={finding.competitor} state={state} />
          </details>
        </li>
      ))}
    </ul>
  );
}
