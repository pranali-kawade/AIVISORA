"use client";

import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Ratio, VisibilityMetrics } from "@/lib/pipeline-types";

const SERIES = [
  "var(--series-1)",
  "var(--series-2)",
  "var(--series-3)",
  "var(--series-4)",
  "var(--series-5)",
  "var(--series-6)",
  "var(--series-7)",
  "var(--series-8)",
];

function pct(ratio: Ratio | undefined | null): number | null {
  if (!ratio || ratio.rate === null) return null;
  return Math.round(ratio.rate * 1000) / 10;
}

function RateTooltip({ active, payload }: { active?: boolean; payload?: { payload: { name: string; value: number } }[] }) {
  if (!active || !payload?.length) return null;
  const { name, value } = payload[0].payload;
  return (
    <div className="rounded-md border border-black/10 bg-[var(--background)] px-3 py-2 text-xs shadow dark:border-white/20">
      <div className="font-medium">{name}</div>
      <div className="text-[var(--chart-text-secondary)]">{value}%</div>
    </div>
  );
}

function RateBarChart({ data }: { data: { name: string; value: number }[] }) {
  if (data.length === 0) {
    return <p className="text-sm text-[var(--chart-text-secondary)]">Not enough data to measure.</p>;
  }
  return (
    <ResponsiveContainer width="100%" height={Math.max(120, data.length * 44)}>
      <BarChart data={data} layout="vertical" margin={{ left: 8, right: 24, top: 4, bottom: 4 }}>
        <XAxis type="number" domain={[0, 100]} tickFormatter={(v) => `${v}%`} stroke="var(--chart-grid)" />
        <YAxis type="category" dataKey="name" width={140} stroke="var(--chart-grid)" tick={{ fill: "var(--chart-text-secondary)", fontSize: 12 }} />
        <Tooltip content={<RateTooltip />} cursor={{ fill: "var(--chart-grid)", opacity: 0.3 }} />
        <Bar
          dataKey="value"
          radius={[0, 4, 4, 0]}
          maxBarSize={28}
          label={{ position: "right", formatter: (v: unknown) => `${v}%`, fill: "var(--foreground)", fontSize: 12 }}
        >
          {data.map((entry, index) => (
            <Cell key={entry.name} fill={SERIES[index % SERIES.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export default function TrackCharts({ metrics }: { metrics: VisibilityMetrics | null | undefined }) {
  if (!metrics) {
    return <p className="text-sm text-[var(--chart-text-secondary)]">Visibility could not be measured from the collected responses.</p>;
  }

  const coreEntries: [string, Ratio][] = [
    ["Mention Rate", metrics.mention_rate],
    ["Recommendation Rate", metrics.recommendation_rate],
    ["Citation Rate", metrics.citation_rate],
  ];
  const coreData = coreEntries
    .map(([name, ratio]) => ({ name, value: pct(ratio) }))
    .filter((d): d is { name: string; value: number } => d.value !== null);
  const unmeasurable = coreEntries.filter(([, ratio]) => pct(ratio) === null).map(([name]) => name);

  const sovBrands = [metrics.target_brand, ...metrics.competitors];
  const sovData = sovBrands
    .map((brand) => ({ name: brand, value: pct(metrics.share_of_voice[brand]) }))
    .filter((d): d is { name: string; value: number } => d.value !== null);

  const sourceNames = Object.keys(metrics.by_source);
  const sourceData = sourceNames
    .map((source) => ({ name: source.replace(/_/g, " "), value: pct(metrics.by_source[source].mention_rate) }))
    .filter((d): d is { name: string; value: number } => d.value !== null);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h3 className="mb-2 text-sm font-semibold">{metrics.target_brand}</h3>
        <RateBarChart data={coreData} />
        {unmeasurable.length > 0 && (
          <p className="mt-1 text-xs text-[var(--chart-text-secondary)]">
            Not measurable (no usable responses): {unmeasurable.join(", ")}
          </p>
        )}
        <p className="mt-1 text-xs text-[var(--chart-text-secondary)]">
          Average mention position: {metrics.average_mention_position.value ?? "N/A"} (n={metrics.average_mention_position.sample_size})
        </p>
      </div>

      {sovData.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm font-semibold">Share of Voice</h3>
          <RateBarChart data={sovData} />
        </div>
      )}

      {sourceData.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm font-semibold">Cross-model visibility (mention rate)</h3>
          <RateBarChart data={sourceData} />
        </div>
      )}
    </div>
  );
}
