import type { GapReport } from "@/lib/pipeline-types";

function statusBadge(status: string) {
  const styles: Record<string, string> = {
    OBSERVED: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200",
    NOT_OBSERVED: "bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-200",
    UNAVAILABLE: "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300",
  };
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${styles[status] ?? ""}`}>
      {status.replace(/_/g, " ")}
    </span>
  );
}

function methodBadge(method: string) {
  const isLlm = method === "llm_grounded";
  return (
    <span
      className={`rounded-full border px-2 py-0.5 text-xs ${
        isLlm
          ? "border-[var(--series-1)] text-[var(--series-1)]"
          : "border-black/20 text-[var(--chart-text-secondary)] dark:border-white/25"
      }`}
      title={
        isLlm
          ? "Identified by an LLM call grounded in the same evidence, beyond the deterministic token-overlap check"
          : "Identified by the deterministic exact-token-overlap check"
      }
    >
      {isLlm ? "LLM-identified" : "deterministic"}
    </span>
  );
}

export default function DiagnoseList({ report }: { report: GapReport | null | undefined }) {
  if (!report || report.findings.length === 0) {
    return <p className="text-sm text-[var(--chart-text-secondary)]">No gap findings are available for this audit.</p>;
  }

  return (
    <ul className="flex flex-col gap-3">
      {report.findings.map((finding, index) => (
        <li key={index} className="rounded-lg border border-black/10 p-3 dark:border-white/15">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{finding.category.replace(/_/g, " ")}</span>
            {statusBadge(finding.status)}
            {methodBadge(finding.detection_method)}
            {finding.competitor && (
              <span className="text-xs text-[var(--chart-text-secondary)]">vs. {finding.competitor}</span>
            )}
          </div>
          <p className="mt-1 text-sm text-[var(--chart-text-secondary)]">{finding.summary}</p>
          {finding.evidence.length > 0 && (
            <p className="mt-1 text-xs text-[var(--chart-text-secondary)]">
              Evidence: {finding.evidence.join(", ")}
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}
