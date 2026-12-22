"use client";

import { useState } from "react";
import type { AuditRequest, ProvidersResponse } from "@/lib/api";

interface AuditFormProps {
  providers: ProvidersResponse | null;
  submitting: boolean;
  onSubmit: (request: AuditRequest) => void;
}

export default function AuditForm({ providers, submitting, onSubmit }: AuditFormProps) {
  const [targetBrand, setTargetBrand] = useState("");
  const [category, setCategory] = useState("");
  const [website, setWebsite] = useState("");
  const [promptCount, setPromptCount] = useState(8);
  const [useOpenai, setUseOpenai] = useState(true);
  const [useAnthropic, setUseAnthropic] = useState(true);
  const [useGemini, setUseGemini] = useState(true);
  const [mode, setMode] = useState<"model" | "search">("model");
  const [country, setCountry] = useState("");
  const [error, setError] = useState<string | null>(null);

  const modelSelected = (useOpenai && providers?.openai_configured)
    || (useAnthropic && providers?.anthropic_configured) || (useGemini && providers?.gemini_configured);
  const canRun = mode === "search" ? providers?.openai_search_configured : modelSelected;

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!targetBrand.trim() || !category.trim()) {
      setError("Target Brand and Category are required.");
      return;
    }
    if (!canRun) {
      setError("Select at least one AI environment.");
      return;
    }
    setError(null);
    onSubmit({
      target_brand: targetBrand.trim(),
      category: category.trim(),
      website: website.trim() || null,
      prompt_count: promptCount,
      mode,
      country: mode === "search" && country.trim() ? country.trim().toUpperCase() : null,
      use_openai: useOpenai && !!providers?.openai_configured,
      use_anthropic: useAnthropic && !!providers?.anthropic_configured,
      use_gemini: useGemini && !!providers?.gemini_configured,
    });
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4 border border-black/8 p-6 dark:border-white/10">
      <h2 className="text-lg font-semibold">Audit Configuration</h2>

      <label className="flex flex-col gap-1 text-sm">
        Target Brand
        <input
          className="border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={targetBrand}
          onChange={(e) => setTargetBrand(e.target.value)}
          placeholder="Acme"
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Category
        <input
          className="border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          placeholder="Project management software"
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Target Website (optional)
        <input
          className="border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          placeholder="https://example.com"
        />
      </label>

      <p className="text-sm text-[var(--chart-text-secondary)]">AiVisora finds up to five competitors mentioned in discovery answers.</p>

      <label className="flex flex-col gap-1 text-sm">
        Prompt Count
        <input
          type="number"
          min={1}
          max={20}
          className="w-24 border border-black/15 px-3 py-2 dark:border-white/20 dark:bg-transparent"
          value={promptCount}
          onChange={(e) => setPromptCount(Number(e.target.value))}
        />
      </label>

      <label className="flex flex-col gap-1 text-sm">
        Measurement mode
        <select value={mode} onChange={(e) => setMode(e.target.value === "search" ? "search" : "model")} className="border px-3 py-2">
          <option value="model">Model recall benchmark</option>
          <option value="search">OpenAI API web search</option>
        </select>
      </label>

      {mode === "search" && (
        <label className="flex flex-col gap-1 text-sm">
          Search country (optional)
          <input value={country} onChange={(e) => setCountry(e.target.value)} placeholder="IN" maxLength={2}
            pattern="[A-Za-z]{2}" className="w-24 border px-3 py-2" />
          <span className="text-xs text-[var(--chart-text-secondary)]">Uses OpenAI API credits. Country is a two-letter code.</span>
          {providers && !providers.openai_search_configured && <span>Set OPENAI_API_KEY to run web search.</span>}
        </label>
      )}

      {mode === "model" && <fieldset className="flex flex-col gap-2 text-sm">
        <legend className="mb-1 font-medium">AI Environments</legend>
        <label className="flex items-center gap-2">
          <input type="checkbox" disabled={!providers?.openai_configured} checked={useOpenai && !!providers?.openai_configured} onChange={(e) => setUseOpenai(e.target.checked)} />
          {providers?.aerolink_openai_configured ? "OpenAI via AeroLink" : "OpenAI API"} {providers && !providers.openai_configured && <span className="text-amber-600">(not configured)</span>}
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" disabled={!providers?.anthropic_configured} checked={useAnthropic && !!providers?.anthropic_configured} onChange={(e) => setUseAnthropic(e.target.checked)} />
          {providers?.aerolink_anthropic_configured ? "Claude via AeroLink" : "Claude (Anthropic API)"} {providers && !providers.anthropic_configured && <span className="text-amber-600">(not configured)</span>}
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" disabled={!providers?.gemini_configured} checked={useGemini && !!providers?.gemini_configured} onChange={(e) => setUseGemini(e.target.checked)} />
          Gemini {providers && !providers.gemini_configured && <span className="text-amber-600">(not configured)</span>}
        </label>
      </fieldset>}

      {providers && !providers.any_ai_provider_configured && (
        <p className="bg-red-100 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
          Configure AeroLink, Gemini, or a direct OpenAI or Anthropic API key in the backend&apos;s .env file.
        </p>
      )}

      {error && <p className="text-sm text-red-600">{error}</p>}

      <button
        type="submit"
        disabled={submitting || !canRun}
        className="mt-2 workspace-primary"
      >
        {submitting ? "Running audit…" : "Run Audit"}
      </button>
    </form>
  );
}
