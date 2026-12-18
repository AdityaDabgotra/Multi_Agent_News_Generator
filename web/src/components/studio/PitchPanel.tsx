"use client";

import clsx from "clsx";
import { Check, Mail, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Pitch, Publisher } from "@/lib/types";
import { CopyButton, SectionHeader, Spinner } from "../ui";

export function PitchPanel({
  busy,
  onPitch,
  pitches,
}: {
  busy: boolean;
  onPitch: (body: { publisherIds: string[]; note: string; customName: string; customEmail: string; customPortal: string }) => void;
  pitches: Pitch[];
}) {
  const [publishers, setPublishers] = useState<Publisher[]>([]);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [note, setNote] = useState("");
  const [custom, setCustom] = useState({ name: "", email: "", portal: "" });

  useEffect(() => {
    api.publishers().then(setPublishers).catch(() => setPublishers([]));
  }, []);

  const ready = chosen.size > 0 || custom.name.trim().length > 0;
  return (
    <section id="pitch" className="scroll-mt-24">
      <SectionHeader step={5} title="Pitch it to editors" hint="Drafts a tailored pitch for each desk. Nothing is sent automatically." />
      <div className="card space-y-5 p-5 sm:p-6">
        <div>
          <span className="label">News desks</span>
          <div className="grid gap-2.5 sm:grid-cols-2">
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
                    "flex items-start gap-3 rounded-xl border-2 p-3.5 text-left transition",
                    on ? "border-brand-600 bg-brand-50 dark:bg-brand-900/30" : "border-ink-200 hover:border-brand-300 dark:border-ink-700",
                  )}
                >
                  <span className={clsx("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md border-2", on ? "border-brand-600 bg-brand-600 text-white" : "border-ink-300 text-transparent dark:border-ink-600")}>
                    <Check className="h-3.5 w-3.5" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-bold text-ink-900 dark:text-white">{p.name}</span>
                    <span className="block text-xs text-ink-500">{p.desk}</span>
                    {p.contact && <span className="block truncate text-xs text-ink-400">{p.contact}</span>}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <details className="rounded-xl border border-ink-200 p-4 dark:border-ink-700">
          <summary className="cursor-pointer text-sm font-semibold text-ink-700 dark:text-ink-200">Add your own outlet</summary>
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

        <div className="flex justify-end">
          <button
            className="btn-primary !px-6"
            disabled={!ready || busy}
            onClick={() => onPitch({ publisherIds: [...chosen], note, customName: custom.name, customEmail: custom.email, customPortal: custom.portal })}
          >
            {busy ? <Spinner /> : <Send className="h-4 w-4" />}
            {busy ? "Drafting…" : "Draft pitches"}
          </button>
        </div>
      </div>

      {pitches.length > 0 && (
        <div className="mt-6 grid gap-4 lg:grid-cols-2">
          {pitches.map((p, i) => (
            <article key={i} className="card flex flex-col p-5 animate-rise">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h4 className="font-bold text-ink-900 dark:text-white">{p.publisher}</h4>
                  <p className="text-xs text-ink-500">{p.desk} · {p.words} words</p>
                </div>
                <span className="chip bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">{p.status.replace(/_/g, " ")}</span>
              </div>
              <p className="mt-4 text-sm font-semibold text-ink-900 dark:text-white">{p.subject}</p>
              <p className="mt-1 text-sm italic text-ink-500">{p.hook}</p>
              <pre className="mt-3 flex-1 whitespace-pre-wrap break-words rounded-xl bg-ink-50 p-4 font-sans text-sm leading-relaxed text-ink-700 dark:bg-ink-950/60 dark:text-ink-200">{p.body}</pre>
              <div className="mt-4 flex flex-wrap gap-2">
                <CopyButton text={`Subject: ${p.subject}\n\n${p.body}`} label="Copy pitch" />
                {p.mailto && (
                  <a className="btn-soft !px-3 !py-1.5 !text-xs" href={p.mailto}>
                    <Mail className="h-3.5 w-3.5" /> Open in email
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
