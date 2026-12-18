"use client";

import clsx from "clsx";
import { ChevronDown, Download, ExternalLink } from "lucide-react";
import { useState } from "react";
import { titleCase } from "@/lib/format";
import type { Package, Verdict } from "@/lib/types";
import { Banner, CopyButton, SectionHeader, StanceChip, VerdictBadge } from "../ui";

type Done = Extract<Package, { refused: false }>;

function toMarkdown(pkg: Done): string {
  return [`# ${pkg.headline}`, "", ...pkg.sentences.map((s) => s.text), ""].join("\n\n").trim() + "\n";
}

function slug(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "article";
}

function VerdictCard({ verdict }: { verdict: Verdict }) {
  const [open, setOpen] = useState(false);
  const own = verdict.sources.filter((s) => s.origin).length;
  const other = new Set(verdict.sources.filter((s) => !s.origin).map((s) => s.publisher)).size;
  return (
    <li className="rounded-xl border border-ink-200/70 dark:border-ink-800">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-start gap-3 p-4 text-left"
      >
        <div className="min-w-0 flex-1">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <VerdictBadge label={verdict.label} />
            <span className="text-xs text-ink-500">
              {own > 0 && "from its own article"}
              {own > 0 && other > 0 && " · "}
              {other > 0 && `${other} other source${other === 1 ? "" : "s"} checked`}
            </span>
          </div>
          <p className="text-sm leading-relaxed text-ink-800 dark:text-ink-100">{verdict.claim}</p>
        </div>
        <ChevronDown className={clsx("mt-1 h-4 w-4 shrink-0 text-ink-400 transition", open && "rotate-180")} />
      </button>
      {open && (
        <ul className="space-y-2.5 border-t border-ink-100 p-4 dark:border-ink-800">
          {verdict.sources.map((s, i) => (
            <li key={i} className="text-sm">
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <StanceChip stance={s.stance} />
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-semibold text-brand-700 hover:underline dark:text-brand-300">
                  {s.publisher} <ExternalLink className="h-3 w-3" />
                </a>
                {s.origin && <span className="text-xs text-ink-400">where the claim came from</span>}
              </div>
              <blockquote className="border-l-2 border-ink-200 pl-3 text-ink-600 dark:border-ink-700 dark:text-ink-300">{s.quote}</blockquote>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Collapsible({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  if (count === 0) return null;
  return (
    <details className="card p-4 text-sm">
      <summary className="cursor-pointer font-semibold text-ink-700 dark:text-ink-200">
        {title} <span className="text-ink-400">({count})</span>
      </summary>
      <div className="mt-3">{children}</div>
    </details>
  );
}

export function ArticleView({ pkg }: { pkg: Package }) {
  if (pkg.refused) {
    return (
      <section id="article" className="scroll-mt-24">
        <SectionHeader step={4} title="Your article" />
        <Banner tone="error">The draft was refused: {pkg.refusalReason ?? "no reason given"}.</Banner>
      </section>
    );
  }
  const counts = pkg.ledger.reduce<Record<string, number>>((acc, v) => {
    acc[v.label] = (acc[v.label] ?? 0) + 1;
    return acc;
  }, {});
  const plain = pkg.sentences.map((s) => s.text).join("\n\n");

  return (
    <section id="article" className="scroll-mt-24">
      <SectionHeader
        step={4}
        title="Your article"
        hint="Review the verdicts before you rely on anything below."
        right={
          <div className="flex gap-2">
            <CopyButton text={`${pkg.headline}\n\n${plain}`} label="Copy text" />
            <button
              className="btn-soft !px-3 !py-1.5 !text-xs"
              onClick={() => {
                const url = URL.createObjectURL(new Blob([toMarkdown(pkg)], { type: "text/markdown" }));
                const a = document.createElement("a");
                a.href = url;
                a.download = `${slug(pkg.headline)}.md`;
                a.click();
                URL.revokeObjectURL(url);
              }}
            >
              <Download className="h-3.5 w-3.5" /> Markdown
            </button>
          </div>
        }
      />
      <div className="grid gap-6 lg:grid-cols-5">
        <article className="card p-6 sm:p-8 lg:col-span-3">
          <div className="mb-4 flex flex-wrap gap-2">
            <span className="chip bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-200">{titleCase(pkg.genre)}</span>
            <span className="chip bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-200">{titleCase(pkg.decision)}</span>
            <span className="chip bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300">{pkg.revisions} revision{pkg.revisions === 1 ? "" : "s"}</span>
          </div>
          <h3 className="font-serif text-3xl font-bold leading-tight tracking-tight text-ink-900 dark:text-white">{pkg.headline}</h3>
          <div className="mt-6 space-y-4 font-serif text-[1.08rem] leading-[1.75] text-ink-800 dark:text-ink-100">
            {pkg.sentences.map((s, i) =>
              s.kind === "attribution" ? (
                <p key={i} className="border-l-4 border-amber-300 pl-4 dark:border-amber-600">{s.text}</p>
              ) : s.kind === "uncertainty_note" ? (
                <p key={i} className="text-sm italic text-ink-500 dark:text-ink-400">{s.text}</p>
              ) : (
                <p key={i}>{s.text}</p>
              ),
            )}
          </div>
          <p className="mt-8 border-t border-ink-100 pt-4 text-xs text-ink-500 dark:border-ink-800">
            Draft awaiting human review. Sentences marked with an amber line come from a single outlet and are not independently confirmed.
          </p>
        </article>

        <aside className="space-y-4 lg:col-span-2">
          <div className="card p-5">
            <h4 className="text-sm font-bold text-ink-900 dark:text-white">Claim verdicts</h4>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {Object.entries(counts).map(([label, n]) => (
                <span key={label} className="flex items-center gap-1 text-xs text-ink-500"><VerdictBadge label={label} />×{n}</span>
              ))}
            </div>
            <ul className="mt-4 space-y-3">
              {pkg.ledger.map((v, i) => <VerdictCard key={i} verdict={v} />)}
            </ul>
          </div>
          <Collapsible title="Notices from the run" count={pkg.warnings.length}>
            <ul className="list-disc space-y-1.5 pl-5 text-ink-500">
              {pkg.warnings.map((w, i) => <li key={i} className="break-words">{w}</li>)}
            </ul>
          </Collapsible>
          <Collapsible title="Disclosures and unknowns" count={pkg.unknowns.length}>
            <ul className="list-disc space-y-1.5 pl-5 text-ink-500">
              {pkg.unknowns.map((u, i) => <li key={i} className="break-words">{u}</li>)}
            </ul>
          </Collapsible>
        </aside>
      </div>
    </section>
  );
}
