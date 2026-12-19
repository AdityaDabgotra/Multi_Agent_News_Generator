"use client";

import clsx from "clsx";
import { BookOpen, Lightbulb, MessageSquareQuote, Newspaper, ShieldCheck, UserRound, Wand2, type LucideIcon } from "lucide-react";
import { titleCase } from "@/lib/format";
import { stepHeaderProps } from "./steps";
import { SectionHeader, Spinner } from "../ui";

const GENRES: [string, string, LucideIcon][] = [
  ["news", "A straight news report", Newspaper],
  ["explainer", "Background and context", Lightbulb],
  ["profile", "Focus on a person or body", UserRound],
  ["commentary", "A reasoned viewpoint", MessageSquareQuote],
  ["verification_report", "What was checked and found", ShieldCheck],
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
    <section id="generate" className="scroll-mt-36">
      <SectionHeader {...stepHeaderProps.generate} />
      <div className="card space-y-6 p-5 sm:p-7">
        <div>
          <span className="label">Style</span>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5" role="radiogroup" aria-label="Article style">
            {GENRES.map(([id, hint, Icon]) => {
              const on = genre === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => setGenre(id)}
                  className={clsx(
                    "group rounded-2xl border p-4 text-left transition duration-200",
                    on ? "border-brand-500 bg-brand-500/10 shadow-glow" : "border-line bg-surface hover:border-brand-400/60 hover:bg-raised/60",
                  )}
                >
                  <span className={clsx("grid h-9 w-9 place-items-center rounded-xl transition", on ? "bg-brand-600 text-white" : "bg-raised text-muted group-hover:text-brand-500")}>
                    <Icon className="h-[18px] w-[18px]" aria-hidden />
                  </span>
                  <span className="mt-3 block text-sm font-bold text-fg">{titleCase(id)}</span>
                  <span className="mt-0.5 block text-xs leading-snug text-muted">{hint}</span>
                </button>
              );
            })}
          </div>
        </div>
        <div>
          <label htmlFor="angle" className="label">Angle or focus (optional)</label>
          <input id="angle" className="input" value={angle} maxLength={300} onChange={(e) => setAngle(e.target.value)} placeholder="e.g. what it means for home-loan borrowers" />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-5">
          <p className="flex items-center gap-2 text-sm text-muted">
            <BookOpen className="h-4 w-4" aria-hidden />
            <span>
              {count === 0 ? "Select at least one source above." : `${count} source${count === 1 ? "" : "s"} selected.`}
              {count === 1 && " With one source, nothing can be cross-checked."}
            </span>
          </p>
          <button className="btn-primary btn-lg" disabled={count === 0 || busy} onClick={onGenerate}>
            {busy ? <Spinner /> : <Wand2 className="h-4 w-4" aria-hidden />}
            {busy ? "Working…" : "Generate article"}
          </button>
        </div>
      </div>
    </section>
  );
}
