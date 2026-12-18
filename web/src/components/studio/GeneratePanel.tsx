"use client";

import clsx from "clsx";
import { Wand2 } from "lucide-react";
import { titleCase } from "@/lib/format";
import { SectionHeader, Spinner } from "../ui";

const GENRES: [string, string][] = [
  ["news", "A straight news report"],
  ["explainer", "Background and context"],
  ["profile", "Focus on a person or body"],
  ["commentary", "A reasoned viewpoint"],
  ["verification_report", "What was checked and found"],
];

export function GeneratePanel({
  count,
  genre,
  setGenre,
  angle,
  setAngle,
  busy,
  onGenerate,
}: {
  count: number;
  genre: string;
  setGenre: (g: string) => void;
  angle: string;
  setAngle: (a: string) => void;
  busy: boolean;
  onGenerate: () => void;
}) {
  return (
    <section id="generate" className="scroll-mt-24">
      <SectionHeader step={3} title="Generate the article" hint="Claims are extracted, cross-checked and written up with their sources." />
      <div className="card space-y-5 p-5 sm:p-6">
        <div>
          <span className="label">Style</span>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5" role="radiogroup" aria-label="Article style">
            {GENRES.map(([id, hint]) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={genre === id}
                onClick={() => setGenre(id)}
                className={clsx(
                  "rounded-xl border-2 p-3 text-left transition",
                  genre === id ? "border-brand-600 bg-brand-50 dark:bg-brand-900/30" : "border-ink-200 hover:border-brand-300 dark:border-ink-700",
                )}
              >
                <span className="block text-sm font-bold text-ink-900 dark:text-white">{titleCase(id)}</span>
                <span className="mt-0.5 block text-xs text-ink-500">{hint}</span>
              </button>
            ))}
          </div>
        </div>
        <div>
          <label htmlFor="angle" className="label">Angle or focus (optional)</label>
          <input id="angle" className="input" value={angle} maxLength={300} onChange={(e) => setAngle(e.target.value)} placeholder="e.g. what it means for home-loan borrowers" />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-ink-500">
            {count === 0 ? "Select at least one source above." : `${count} source${count === 1 ? "" : "s"} selected.`}
            {count === 1 && " With one source, nothing can be cross-checked."}
          </p>
          <button className="btn-primary !px-6" disabled={count === 0 || busy} onClick={onGenerate}>
            {busy ? <Spinner /> : <Wand2 className="h-4 w-4" />}
            {busy ? "Working…" : "Generate article"}
          </button>
        </div>
      </div>
    </section>
  );
}
