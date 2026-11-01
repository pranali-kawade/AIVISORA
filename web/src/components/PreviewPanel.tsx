"use client";
import { useState } from "react";

export default function PreviewPanel({ url }: { url: string }) {
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [checklist, setChecklist] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);

  async function run() {
    setLoading(true);
    const res = await fetch("http://localhost:8000/optimize/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    setBefore(data.before_html || "");
    setAfter(data.after_html || "");
    setChecklist(data.checklist || []);
    setLoading(false);
  }

  return (
    <div>
      <button onClick={run} disabled={loading} className="rounded border px-3 py-1 text-xs">
        {loading ? "Loading..." : "Preview"}
      </button>
      <p className="mt-2 text-xs text-[var(--chart-text-secondary)]">
        Simulated preview. Not your live site and not a prediction of AI visibility. Block position is illustrative.
      </p>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <iframe srcDoc={before} sandbox="" className="h-64 w-full border" />
        <iframe srcDoc={after} sandbox="" className="h-64 w-full border" />
      </div>
      {checklist.length > 0 && (
        <table className="mt-3 text-xs">
          <tbody>
            {checklist.map((r, i) => (
              <tr key={i}>
                <td>{r.row}</td>
                <td>{r.before}</td>
                <td>{r.after}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
