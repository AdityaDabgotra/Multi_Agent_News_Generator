"use client";

import clsx from "clsx";
import { Check, Mail, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Pitch, Publisher } from "@/lib/types";
import { stepHeaderProps } from "./steps";
import { CopyButton, SectionHeader, Spinner } from "../ui";

export function PitchPanel({
  busy,
  onPitch,
  pitches,
  isQuickDraft = false,
}: {
  busy: boolean;
  onPitch: (body: { publisherIds: string[]; note: string; customName: string; customEmail: string; customPortal: string }) => void;
  pitches: Pitch[];
  isQuickDraft?: boolean;
}) {
  const [loading, setLoading] = useState(true);
  const [publishers, setPublishers] = useState<Publisher[]>([]);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [note, setNote] = useState("");
  const [custom, setCustom] = useState({ name: "", email: "", portal: "" });

  useEffect(() => {
    api.publishers().then(setPublishers).catch(() => setPublishers([])).finally(() => setLoading(false));
  }, []);

  const ready = chosen.size > 0 || custom.name.trim().length > 0;
  return (
    <section id="pitch" className="scroll-mt-36">
      <SectionHeader {...stepHeaderProps.pitch} />
      <div className="card space-y-6 p-5 sm:p-8">
        <div>
          <span className="label">News desks</span>
          {loading ? <div className="skeleton h-16" /> : !publishers.length && <p className="text-sm text-muted">No desks available yet. You can add an outlet below.</p>}
          <div className="grid gap-3 sm:grid-cols-2">
            {publishers.map((p) => {
              const on = chosen.has(p.id);
              return (
                <button
                  key={p.id}
                  type="button"
                  role="checkbox"
                  aria-checked={on}
                  onClick={() => {
                    const next = new Set(chosen);
                    if (!next.delete(p.id)) next.add(p.id);
                    setChosen(next);
                  }}
                  className={clsx(
                    "flex items-start gap-3.5 rounded-2xl border p-4 text-left transition duration-200",
                    on ? "border-brand-500 bg-brand-500/10 shadow-glow" : "border-line bg-surface hover:border-brand-400/60 hover:bg-raised/60",
                  )}
                >
                  <span className={clsx("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md border-2 transition", on ? "border-brand-600 bg-brand-600 text-white" : "border-line text-transparent")}>
                    <Check className="h-3.5 w-3.5" aria-hidden />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-bold text-fg">{p.name}</span>
                    <span className="block text-xs text-muted">{p.desk}</span>
                    {p.contact && <span className="block truncate text-xs text-muted/80">{p.contact}</span>}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <details className="group rounded-2xl border border-line bg-raised/30 p-4">
          <summary className="cursor-pointer text-sm font-semibold text-fg">Add your own outlet</summary>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            {(
              [
                ["name", "Outlet name", "Global News Desk"],
                ["email", "Contact email", "editor@portal.example"],
                ["portal", "Submission page", "https://portal.example/submit"],
              ] as const
            ).map(([key, label, placeholder]) => (
              <div key={key}>
                <label className="label" htmlFor={`c-${key}`}>{label}</label>
                <input id={`c-${key}`} className="input" value={custom[key]} placeholder={placeholder} maxLength={200} onChange={(e) => setCustom({ ...custom, [key]: e.target.value })} />
              </div>
            ))}
          </div>
        </details>

        <div>
          <label className="label" htmlFor="note">Note to the editor (optional)</label>
          <input id="note" className="input" value={note} maxLength={300} placeholder="Why this fits your desk" onChange={(e) => setNote(e.target.value)} />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-5">
          <p className="text-xs text-muted">
            {isQuickDraft
              ? "Pitches use only facts from this Quick draft and label it as not independently verified."
              : "Pitches are grounded in your latest article."}
          </p>
          <button
            className="btn-primary btn-lg"
            disabled={!ready || busy}
            onClick={() => onPitch({ publisherIds: [...chosen], note, customName: custom.name, customEmail: custom.email, customPortal: custom.portal })}
          >
            {busy ? <Spinner /> : <Send className="h-4 w-4" aria-hidden />}
            {busy ? "Drafting…" : "Draft pitches"}
          </button>
        </div>
      </div>

      {pitches.length > 0 && (
        <div className="mt-8 grid gap-4" aria-label="Drafted pitches">
          {pitches.map((p, i) => (
            <article key={i} className="card flex animate-rise flex-col p-5 sm:p-8">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h4 className="text-xl font-semibold text-fg">{p.publisher}</h4>
                  <p className="text-xs text-muted">{p.desk} · {p.words} words</p>
                </div>
                <span className="chip bg-emerald-500/15 text-emerald-800 ring-1 ring-inset ring-emerald-500/30 dark:text-emerald-300">{p.status.replace(/_/g, " ")}</span>
              </div>
              <p className="mt-6 border-t border-line pt-6 font-serif text-2xl font-semibold text-fg">{p.subject}</p>
              <p className="mt-1 text-sm text-muted">{p.hook}</p>
              <pre className="mt-4 max-w-[76ch] whitespace-pre-wrap break-words font-sans text-[15px] leading-7 text-fg/90">{p.body}</pre>
              <div className="mt-4 flex flex-wrap gap-2">
                <CopyButton text={`Subject: ${p.subject}\n\n${p.body}`} label="Copy pitch" />
                {p.mailto && (
                  <a className="btn-soft btn-sm" href={p.mailto}>
                    <Mail className="h-3.5 w-3.5" aria-hidden /> Open in email
                  </a>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
