"use client";

import clsx from "clsx";
import { ArrowDown, ChevronDown, Download, ExternalLink } from "lucide-react";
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

export function ClaimAuditTable({ ledger }: { ledger: Verdict[] }) {
  const [filter, setFilter] = useState("");
  const [search, setSearch] = useState("");
  const rows = ledger.map((item,i) => ({item,i})).filter(({item}) =>
    (!filter || item.label === filter) && item.claim.toLowerCase().includes(search.trim().toLowerCase())
  );

  return (
    <div id="claim-audit" className="scroll-mt-36">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
        <h3 className="text-xl font-semibold">Claim evidence <span className="ml-2 text-sm text-muted">{ledger.length}</span></h3>
        {!!ledger.length && (
          <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
            <input type="search" className="input sm:!w-48" aria-label="Search claims" placeholder="Search claims" value={search} onChange={e => setSearch(e.target.value)} />
            <select className="input sm:!w-auto" value={filter} aria-label="Filter verdicts" onChange={e => setFilter(e.target.value)}>
              <option value="">All verdicts</option>
              {Array.from(new Set(ledger.map(v => v.label))).map(label => <option key={label} value={label}>{titleCase(label)}</option>)}
            </select>
          </div>
        )}
      </div>
      <div className="card divide-y divide-line overflow-hidden">
        {!rows.length && <p className="p-6 text-sm text-muted">{ledger.length ? "No claims match these filters." : "No claims recorded for this article."}</p>}
        {rows.map(({item,i}) => (
          <details className="group" key={i}>
            <summary className="flex list-none items-start gap-3 p-4 transition hover:bg-raised/40 sm:gap-5 sm:p-6 [&::-webkit-details-marker]:hidden">
              <span className="mt-1 font-mono text-xs text-muted">[{i+1}]</span>
              <span className="min-w-0 flex-1">
                <span className="mb-2 flex flex-wrap items-center gap-3">
                  <VerdictBadge label={item.label} />
                  <span className="text-xs text-muted">{item.sources.length} source excerpt{item.sources.length === 1 ? "" : "s"}</span>
                </span>
                <span className="text-[15px] leading-relaxed">{item.claim}</span>
              </span>
              <ChevronDown size={18} className="mt-1 text-muted transition group-open:rotate-180" aria-hidden />
            </summary>
            <ul className="animate-fade space-y-4 bg-canvas/60 p-5 sm:px-10">
              {!item.sources.length && <li className="text-sm text-muted">No excerpts available for this claim.</li>}
              {item.sources.map((s,j) => (
                <li key={j}>
                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <StanceChip stance={s.stance} />
                    <a className="inline-flex items-center gap-1 font-semibold text-accent hover:underline" href={s.url} target="_blank" rel="noopener noreferrer">
                      {s.publisher}<ExternalLink size={13} aria-hidden />
                    </a>
                    {s.origin && <span className="text-muted">Original report</span>}
                  </div>
                  <blockquote className="mt-2 border-l-2 border-accent/40 pl-4 text-lg leading-relaxed text-fg/90">{s.quote}</blockquote>
                </li>
              ))}
            </ul>
          </details>
        ))}
      </div>
    </div>
  );
}

function Collapsible({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  if (count === 0) return null;
  return (
    <details className="rounded-2xl border border-line bg-surface text-sm">
      <summary className="flex cursor-pointer items-center justify-between px-4 py-3 font-semibold text-fg hover:bg-raised/40">
        <span>{title}</span>
        <span className="font-mono text-xs font-normal text-muted tabular">({count})</span>
      </summary>
      <div className="border-t border-line px-4 py-3">{children}</div>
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
    <section id="article" className="scroll-mt-36 space-y-8">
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

      <div className="grid gap-7 xl:grid-cols-12 xl:items-start">
        <div className="xl:col-span-8">
          <article className="card p-6 sm:p-10">
            <div className="mb-6 flex flex-wrap items-center gap-3 text-xs">
              <span className="chip bg-accent/10 text-accent">{titleCase(pkg.genre)}</span>
              <span>{titleCase(pkg.decision)}</span>
              <span className="ml-auto text-muted">Revision {pkg.revisions}</span>
            </div>
            <h3 className="max-w-[26ch] font-serif text-3xl font-semibold leading-[1.14] tracking-[-0.02em] text-fg sm:text-[2.5rem]">
              {pkg.headline}
            </h3>

            <div className="mt-7 max-w-[65ch] space-y-5 font-serif text-[1.12rem] leading-[1.82] text-fg/90">
              {pkg.sentences.map((s, i) =>
                s.kind === "attribution" ? (
                  <aside
                    key={i}
                    className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-amber-900 dark:text-amber-200"
                  >
                    <p className="font-mono text-[10px] font-bold uppercase tracking-[0.07em]">
                      Single source · review needed
                    </p>
                    <p className="mt-1 font-serif text-[1.03rem] italic leading-[1.68]">
                      {s.text}
                    </p>
                  </aside>
                ) : s.kind === "uncertainty_note" ? (
                  <p key={i} className="text-[0.95rem] italic leading-relaxed text-muted">{s.text}</p>
                ) : (
                  <p
                    key={i}
                    className={clsx(
                      i === 0 &&
                        "first-letter:float-left first-letter:mr-3 first-letter:font-serif first-letter:text-[3.6rem] first-letter:font-semibold first-letter:leading-[0.82] first-letter:text-accent",
                    )}
                  >
                    {s.text}
                  </p>
                ),
              )}
            </div>

            <p className="mt-10 border-t border-line pt-4 text-xs leading-relaxed text-muted">
              Draft awaiting human review. Highlighted passages rely on a single outlet and need independent confirmation.
            </p>
          </article>
        </div>

        <aside className="space-y-4 xl:col-span-4 xl:sticky xl:top-28">
          <div className="rounded-2xl border border-line bg-surface p-5">
            <div className="flex items-baseline justify-between gap-2">
              <h4 className="text-lg font-semibold text-fg">Claim summary</h4>
              <span className="font-mono text-xs text-muted tabular">
                {pkg.ledger.length} claim{pkg.ledger.length === 1 ? "" : "s"}
              </span>
            </div>

            <div className="mt-4">
              <VerdictBar counts={counts} />
            </div>

            <dl className="mt-4 divide-y divide-line border-y border-line text-sm">
              {Object.entries(counts).map(([label, n]) => (
                <div key={label} className="flex items-center justify-between gap-3 py-2.5">
                  <dt><VerdictBadge label={label} /></dt>
                  <dd className="font-mono text-xs text-fg tabular">{n}</dd>
                </div>
              ))}
            </dl>

            <a
              href="#claim-audit"
              className="btn-outline mt-4 w-full justify-between !py-2 !text-xs"
            >
              <span>Inspect claims</span>
              <ArrowDown className="h-3.5 w-3.5" aria-hidden />
            </a>
          </div>

          <Collapsible title="Notices from the run" count={pkg.warnings.length}>
            <ul className="list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-muted">
              {pkg.warnings.map((w, i) => <li key={i} className="break-words">{w}</li>)}
            </ul>
          </Collapsible>
          <Collapsible title="Disclosures and unknowns" count={pkg.unknowns.length}>
            <ul className="list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-muted">
              {pkg.unknowns.map((u, i) => <li key={i} className="break-words">{u}</li>)}
            </ul>
          </Collapsible>
        </aside>
      </div>

      {/* Full-width expandable Evidence Ledger */}
      <ClaimAuditTable ledger={pkg.ledger} />
    </section>
  );
}
