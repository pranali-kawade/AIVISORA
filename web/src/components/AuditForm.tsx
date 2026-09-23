"use client";

import { useState } from "react";
import type { AuditRequest, ProvidersResponse } from "@/lib/api";

function parseCompetitors(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(",")) {
    const name = part.trim();
    const key = name.toLowerCase();
    if (name && !seen.has(key)) {
      seen.add(key);
      out.push(name);
    }
  }
  return out;
}

interface AuditFormProps {
  providers: ProvidersResponse | null;
  submitting: boolean;
  onSubmit: (request: AuditRequest) => void;
}

export default function AuditForm({ providers, submitting, onSubmit }: AuditFormProps) {
  const [targetBrand, setTargetBrand] = useState("");
  const [category, setCategory] = useState("");
  const [website, setWebsite] = useState("");
  const [competitorsRaw, setCompetitorsRaw] = useState("");
  const [promptCount, setPromptCount] = useState(8);
  const [useGemini, setUseGemini] = useState(true);
  const [useOpenrouter, setUseOpenrouter] = useState(true);
  const [useGroq, setUseGroq] = useState(true);
  const [error, setError] = useState<string | null>(null);

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!targetBrand.trim() || !category.trim()) {
      setError("Target Brand and Category are required.");
      return;
    }
    if (!useGemini && !useOpenrouter && !useGroq) {
      setError("Select at least one AI environment.");
      return;
    }
    setError(null);
    onSubmit({
      target_brand: targetBrand.trim(),
      category: category.trim(),
      website: website.trim() || null,
      competitors: parseCompetitors(competitorsRaw),
      competitor_sites: {},
      prompt_count: promptCount,
      use_gemini: useGemini,
      use_openrouter: useOpenrouter,
      use_groq: useGroq,
    });
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4 rounded-xl border border-black/10 p-6 dark:border-white/15">
      <h2 className="text-lg font-semibold">Audit Configuration</h2>

      <label className="flex flex-col gap-1 text-sm">
        Target Brand
        <input
          className="rounded-md border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={targetBrand}
          onChange={(e) => setTargetBrand(e.target.value)}
          placeholder="Acme"
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Category
        <input
          className="rounded-md border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          placeholder="Project management software"
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Target Website (optional)
        <input
          className="rounded-md border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          placeholder="https://example.com"
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Competitors (comma-separated)
        <input
          className="rounded-md border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={competitorsRaw}
          onChange={(e) => setCompetitorsRaw(e.target.value)}
          placeholder="Asana, Monday.com, ClickUp"
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Prompt Count
        <input
          type="number"
          min={1}
          max={20}
          className="w-24 rounded-md border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={promptCount}
          onChange={(e) => setPromptCount(Number(e.target.value))}
        />
      </label>

      <fieldset className="flex flex-col gap-2 text-sm">
        <legend className="mb-1 font-medium">AI Environments</legend>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={useGemini} onChange={(e) => setUseGemini(e.target.checked)} />
          Gemini {providers && !providers.gemini_configured && <span className="text-amber-600">(not configured)</span>}
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={useOpenrouter} onChange={(e) => setUseOpenrouter(e.target.checked)} />
          OpenRouter {providers && !providers.openrouter_configured && <span className="text-amber-600">(not configured)</span>}
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={useGroq} onChange={(e) => setUseGroq(e.target.checked)} />
          Groq {providers && !providers.groq_configured && <span className="text-amber-600">(not configured)</span>}
        </label>
      </fieldset>

      {providers && !providers.any_ai_provider_configured && (
        <p className="rounded-md bg-red-100 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
          No AI provider is configured on the backend. Set at least one of GEMINI_API_KEY, OPENROUTER_API_KEY, or
          GROQ_API_KEY in the backend&apos;s .env file.
        </p>
      )}

      {error && <p className="text-sm text-red-600">{error}</p>}

      <button
        type="submit"
        disabled={submitting}
        className="mt-2 rounded-md bg-[#800020] px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
      >
        {submitting ? "Running audit…" : "Run Audit"}
      </button>
    </form>
  );
}
