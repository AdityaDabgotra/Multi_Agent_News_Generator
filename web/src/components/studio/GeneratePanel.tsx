"use client";

import clsx from "clsx";
import { BookOpen, Lightbulb, MessageSquareQuote, Newspaper, ShieldCheck, UserRound, Wand2, Zap, type LucideIcon } from "lucide-react";
import { titleCase } from "@/lib/format";
import type { GenerateMode } from "@/lib/types";
import { stepHeaderProps } from "./steps";
import { SectionHeader, Spinner } from "../ui";

const MODES: [GenerateMode, string, string, LucideIcon][] = [
  ["quick", "Quick draft", "Write from selected articles and flag potential errors. No independent verification.", Zap],
  ["deep", "Deep verify", "Compare each claim across sources and inspect the evidence behind it.", ShieldCheck],
];

const GENRES: [string, string, LucideIcon][] = [
  ["news", "A straight news report", Newspaper],
  ["explainer", "Background and context", Lightbulb],
  ["profile", "A person or organization", UserRound],
  ["commentary", "A reasoned viewpoint", MessageSquareQuote],
  ["verification_report", "What was checked and found", ShieldCheck],
];

export function GeneratePanel({
  count,
  mode,
  setMode,
  genre,
  setGenre,
  angle,
  setAngle,
  words,
  setWords,
  busy,
  onGenerate,
}: {
  count: number;
  mode: GenerateMode;
  setMode: (m: GenerateMode) => void;
  genre: string;
  setGenre: (g: string) => void;
  angle: string;
  setAngle: (a: string) => void;
  words: number;
  setWords: (w: number) => void;
  busy: boolean;
  onGenerate: () => void;
}) {
  return (
    <section id="generate" className="scroll-mt-36">
      <SectionHeader {...stepHeaderProps.generate} />
      <div className="card space-y-7 p-5 sm:p-8">
        <div>
          <span className="label">Mode</span>
          <div className="grid gap-3 sm:grid-cols-2" role="radiogroup" aria-label="Generation mode">
            {MODES.map(([id, title, hint, Icon]) => {
              const on = mode === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => setMode(id)}
                  className={clsx(
                    "group flex items-start gap-3.5 rounded-2xl border p-4 text-left transition duration-200",
                    on ? "border-brand-500 bg-brand-500/10 shadow-glow" : "border-line bg-surface hover:border-brand-400/60 hover:bg-raised/60",
                  )}
                >
                  <span className={clsx("mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl transition", on ? "bg-brand-600 text-white" : "bg-raised text-muted group-hover:text-brand-500")}>
                    <Icon className="h-[18px] w-[18px]" aria-hidden />
                  </span>
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2 text-sm font-bold text-fg">
                      {title}
                      {id === "quick" && (
                        <span className="chip !py-0.5 bg-amber-500/15 text-[11px] text-amber-900 ring-1 ring-inset ring-amber-500/30 dark:text-amber-300">
                          Default
                        </span>
                      )}
                    </span>
                    <span className="mt-0.5 block text-xs leading-snug text-muted">{hint}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>
        <div>
          <span className="label">Style</span>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5" role="radiogroup" aria-label="Article style">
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
                    "group flex flex-col items-start rounded-2xl border p-4 text-left transition duration-200",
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
          <label htmlFor="words" className="label">Target length · {words} words</label>
          <input id="words" type="range" className="word-range" style={{background: `linear-gradient(to right, #3579ff ${(words-50)/9.5}%, rgb(var(--line)) 0%)`}} min={50} max={1000} step={50} value={words} onChange={(e) => setWords(Number(e.target.value))} />
          <div className="mt-2 flex flex-wrap gap-2">
            {([["Brief", 50], ["Standard", 200], ["Detailed", 500], ["Investigation", 1000]] as const).map(([name, n]) => (
              <button key={n} type="button" aria-pressed={words === n} onClick={() => setWords(n)}
                className={clsx("rounded-full border px-3 py-1 text-xs font-bold", words === n ? "border-brand-500 bg-brand-500/10 text-fg" : "border-line text-muted")}>
                {name} · {n}
              </button>
            ))}
          </div>
          {mode === "deep" && words > 400 && (
            <p className="mt-2 text-xs text-muted">Long Deep verify articles need 6 or more detailed sources and take much longer. The article stops when the facts run out.</p>
          )}
          {mode === "quick" && (
            <p className="mt-2 text-xs text-muted">Quick draft reads up to 20,000 characters per source.</p>
          )}
        </div>
        <div>
          <label htmlFor="angle" className="label">Angle or focus (optional)</label>
          <input id="angle" className="input" value={angle} maxLength={300} onChange={(e) => setAngle(e.target.value)} placeholder="e.g. what it means for home-loan borrowers" />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-5">
          <p className="flex items-center gap-2 text-sm text-muted">
            <BookOpen className="h-4 w-4" aria-hidden />
            <span>
              {count === 0 ? "Select at least one source in Sources." : `${count} source${count === 1 ? "" : "s"} selected.`}
              {mode === "deep" && count === 1 && " With one source, nothing can be cross-checked."}
            </span>
          </p>
          <button className="btn-primary btn-lg" disabled={count === 0 || busy} onClick={onGenerate}>
            {busy ? <Spinner /> : <Wand2 className="h-4 w-4" aria-hidden />}
            {busy ? "Working…" : mode === "quick" ? "Generate quick draft" : "Generate article"}
          </button>
        </div>
      </div>
    </section>
  );
}
