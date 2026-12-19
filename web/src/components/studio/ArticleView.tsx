"use client";

import clsx from "clsx";
import { ChevronDown, Download, ExternalLink } from "lucide-react";
import { useState } from "react";
import { titleCase } from "@/lib/format";
import type { Package, Verdict } from "@/lib/types";
import { stepHeaderProps } from "./steps";
import { Banner, CopyButton, SectionHeader, StanceChip, VerdictBadge, VerdictBar } from "../ui";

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
    <li className={clsx("overflow-hidden rounded-xl border bg-surface transition", open ? "border-brand-400/50" : "border-line hover:border-brand-400/40")}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-start gap-3 p-4 text-left">
        <div className="min-w-0 flex-1">
          <div className="mb-2.5 flex flex-wrap items-center gap-2">
            <VerdictBadge label={verdict.label} />
            <span className="text-xs text-muted">
              {own > 0 && "from its own article"}
              {own > 0 && other > 0 && " · "}
              {other > 0 && `${other} other source${other === 1 ? "" : "s"} checked`}
            </span>
          </div>
          <p className="text-sm leading-relaxed text-fg">{verdict.claim}</p>
        </div>
        <ChevronDown className={clsx("mt-1 h-4 w-4 shrink-0 text-muted transition duration-200", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <ul className="animate-fade space-y-3.5 border-t border-line bg-raised/40 p-4">
          {verdict.sources.map((s, i) => (
            <li key={i} className="text-sm">
              <div className="mb-1.5 flex flex-wrap items-center gap-2">
                <StanceChip stance={s.stance} />
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-semibold text-brand-700 underline-offset-2 hover:underline dark:text-brand-300">
                  {s.publisher} <ExternalLink className="h-3 w-3" aria-hidden />
                </a>
                {s.origin && <span className="text-xs text-muted">where the claim came from</span>}
              </div>
              <blockquote className="border-l-2 border-brand-400/50 pl-3 font-serif text-[15px] italic leading-relaxed text-muted">{s.quote}</blockquote>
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
      <summary className="cursor-pointer font-semibold text-fg">
        {title} <span className="font-normal text-muted">({count})</span>
      </summary>
      <div className="mt-3">{children}</div>
    </details>
  );
}

export function ArticleView({ pkg }: { pkg: Package }) {
  if (pkg.refused) {
    return (
      <section id="article" className="scroll-mt-36">
        <SectionHeader step={stepHeaderProps.article.step} title={stepHeaderProps.article.title} />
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
    <section id="article" className="scroll-mt-36">
      <SectionHeader
        {...stepHeaderProps.article}
        right={
          <div className="flex gap-2">
            <CopyButton text={`${pkg.headline}\n\n${plain}`} label="Copy text" />
            <button
              className="btn-soft btn-sm"
              onClick={() => {
                const url = URL.createObjectURL(new Blob([toMarkdown(pkg)], { type: "text/markdown" }));
                const a = document.createElement("a");
                a.href = url;
                a.download = `${slug(pkg.headline)}.md`;
                a.click();
                URL.revokeObjectURL(url);
              }}
            >
              <Download className="h-3.5 w-3.5" aria-hidden /> Markdown
            </button>
          </div>
        }
      />
      <div className="grid gap-6 lg:grid-cols-5">
        <article className="card relative overflow-hidden p-6 sm:p-10 lg:col-span-3">
          <div aria-hidden className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-brand-500 via-sky-400 to-amber-400" />
          <div className="mb-5 flex flex-wrap gap-2">
            <span className="chip bg-brand-500/15 text-brand-700 ring-1 ring-inset ring-brand-400/30 dark:text-brand-200">{titleCase(pkg.genre)}</span>
            <span className="chip bg-amber-500/15 text-amber-900 ring-1 ring-inset ring-amber-500/30 dark:text-amber-300">{titleCase(pkg.decision)}</span>
            <span className="chip bg-raised text-muted ring-1 ring-inset ring-line">{pkg.revisions} revision{pkg.revisions === 1 ? "" : "s"}</span>
          </div>
          <h3 className="font-serif text-4xl font-semibold leading-[1.1] tracking-tight text-fg">{pkg.headline}</h3>
          <div className="mt-8 space-y-5 font-serif text-[1.15rem] leading-[1.8] text-fg/90">
            {pkg.sentences.map((s, i) =>
              s.kind === "attribution" ? (
                <p key={i} className="rounded-r-xl border-l-4 border-amber-500 bg-amber-500/[.07] py-2 pl-4 pr-3">{s.text}</p>
              ) : s.kind === "uncertainty_note" ? (
                <p key={i} className="text-sm italic text-muted">{s.text}</p>
              ) : (
                <p key={i} className={clsx(i === 0 && "first-letter:float-left first-letter:mr-3 first-letter:font-serif first-letter:text-6xl first-letter:font-semibold first-letter:leading-[.8] first-letter:text-brand-600 dark:first-letter:text-brand-300")}>{s.text}</p>
              ),
            )}
          </div>
          <p className="mt-10 border-t border-line pt-4 text-xs leading-relaxed text-muted">
            Draft awaiting human review. Sentences marked with an amber line come from a single outlet and are not independently confirmed.
          </p>
        </article>

        <aside className="space-y-4 lg:col-span-2 lg:sticky lg:top-40 lg:max-h-[calc(100dvh-11rem)] lg:self-start lg:overflow-y-auto lg:pr-1">
          <div className="card p-5">
            <div className="flex items-baseline justify-between">
              <h4 className="text-sm font-bold text-fg">Claim verdicts</h4>
              <span className="text-xs text-muted">{pkg.ledger.length} claim{pkg.ledger.length === 1 ? "" : "s"}</span>
            </div>
            <div className="mt-3"><VerdictBar counts={counts} /></div>
            <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1.5">
              {Object.entries(counts).map(([label, n]) => (
                <span key={label} className="flex items-center gap-1 text-xs text-muted"><VerdictBadge label={label} />×{n}</span>
              ))}
            </div>
            <ul className="mt-5 space-y-3">
              {pkg.ledger.map((v, i) => <VerdictCard key={i} verdict={v} />)}
            </ul>
          </div>
          <Collapsible title="Notices from the run" count={pkg.warnings.length}>
            <ul className="list-disc space-y-1.5 pl-5 text-muted">
              {pkg.warnings.map((w, i) => <li key={i} className="break-words">{w}</li>)}
            </ul>
          </Collapsible>
          <Collapsible title="Disclosures and unknowns" count={pkg.unknowns.length}>
            <ul className="list-disc space-y-1.5 pl-5 text-muted">
              {pkg.unknowns.map((u, i) => <li key={i} className="break-words">{u}</li>)}
            </ul>
          </Collapsible>
        </aside>
      </div>
    </section>
  );
}
