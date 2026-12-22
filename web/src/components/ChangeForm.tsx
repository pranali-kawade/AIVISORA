"use client";

import { useState } from "react";

export default function ChangeForm({ onRecord }: { onRecord: (note: string) => Promise<void> }) {
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setStatus(null);
    try {
      await onRecord(note.trim());
      setNote("");
      setStatus("Change recorded. Rerun your saved prompts to measure again.");
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer">Record a change</summary>
      <form onSubmit={submit} className="mt-2 flex flex-col gap-2">
        <label className="flex flex-col gap-1">
          What changed?
          <textarea rows={2} value={note} onChange={(event) => setNote(event.target.value)}
            maxLength={2000} className="border px-3 py-2" />
        </label>
        <button disabled={saving || !note.trim()} className="self-start border px-3 py-1 disabled:opacity-50">
          {saving ? "Saving…" : "Save change"}
        </button>
        {status && <p role="status" className="text-xs">{status}</p>}
      </form>
    </details>
  );
}
