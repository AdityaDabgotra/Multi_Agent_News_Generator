"use client";

import clsx from "clsx";
import { AlertTriangle, Clock, Cpu, Download, ExternalLink, Hash, Layers } from "lucide-react";
import { titleCase } from "@/lib/format";
import type { QuickCheckItem, QuickDraft } from "@/lib/types";
import { SourceTierBadge } from "./ArticleGrid";
import { stepHeaderProps } from "./steps";
import { Banner, CopyButton, SectionHeader } from "../ui";

type DoneQuick = Extract<QuickDraft, { refused: false }>;

const INCOMPLETE_CHECK = "The AI checker did not finish. Only number checks ran. Verify all claims manually.";

const EMPTY_CHECKS_WARNING =
  "Automatic checks found nothing. They are known to miss errors, including reversed comparisons. Check every number, rank and comparison against the sources yourself.";

function slug(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "quick-draft";
}

function toMarkdown(draft: DoneQuick): string {
  const sources = draft.sources.map(
    (s) => `${s.number}. [${s.title}](${s.url}) — ${s.publisher} (${s.tierLabel})`,
  );
  const checks = draft.checkItems.map((c) => {
    const label = c.kind === "number_check" ? "Number check" : "AI check";
    const corr = c.correction ? ` Correction: ${c.correction}` : "";
    return `- **[${label} · ${c.location}]** ${c.issue}${corr}`;
  });
  return [
    `# ${draft.headline}`,
    "",
    "> **Not independently verified.** Quick draft generated from the selected sources below. Review every flagged item before publishing.",
    "",
    ...draft.paragraphs,
    "",
    "## Sources",
    ...sources,
    "", "## Check before publishing",
    ...(!draft.checkerModelId ? [INCOMPLETE_CHECK] : []),
    ...(checks.length || !draft.checkerModelId ? checks : [EMPTY_CHECKS_WARNING]),
    "",
  ].join("\n");
}

function renderWithCitations(text: string) {
  const parts = text.split(/(\[\s*\d+(?:\s*[-–,;]\s*\d+)*\s*\])/g);
  return parts.map((part, i) => {
    const match = /^\[\s*(\d+)/.exec(part);
    if (!match) return <span key={i}>{part}</span>;
    const first = Number(match[1]);
    return (
      <a
        key={i}
        href={`#quick-source-${first}`}
        className="ml-0.5 rounded px-1 font-sans text-xs font-bold text-brand-700 hover:bg-brand-500/15 hover:underline dark:text-brand-300"
        title={`Jump to source ${first}`}
      >
        {part}
      </a>
    );
  });
}

function CheckCard({ item }: { item: QuickCheckItem }) {
  const isError = item.severity === "error";
  return (
    <li
      className={clsx(
        "rounded-xl border p-3.5 text-sm",
        isError ? "border-rose-500/40 bg-rose-500/[.06]" : "border-amber-500/35 bg-amber-500/[.05]",
      )}
    >
      <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
        <span
          className={clsx(
            "chip !py-0.5 text-[11px] ring-1 ring-inset",
            item.kind === "number_check"
              ? "bg-rose-500/15 text-rose-800 ring-rose-500/30 dark:text-rose-300"
              : "bg-amber-500/15 text-amber-900 ring-amber-500/30 dark:text-amber-300",
          )}
        >
          {item.kind === "number_check" ? "Number check" : "AI check"}
        </span>
        <span className="chip !py-0.5 bg-raised text-[11px] text-muted ring-1 ring-inset ring-line">
          {titleCase(item.location)}
        </span>
        {item.category && item.category !== "other" && (
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted">{item.category}</span>
        )}
      </div>
      <p className="font-medium leading-snug text-fg">{item.issue}</p>
      {item.statement && (
        <p className="mt-1.5 border-l-2 border-line pl-2.5 font-serif text-[13px] italic text-muted">
          “{item.statement}”
        </p>
      )}
      {item.correction && (
        <p className="mt-1.5 text-xs text-fg/85">
          <span className="font-semibold">Suggested check:</span> {item.correction}
        </p>
      )}
    </li>
  );
}

export function QuickDraftView({ draft }: { draft: QuickDraft }) {
  if (draft.refused) {
    return (
      <section id="article" className="scroll-mt-36">
        <SectionHeader step={stepHeaderProps.article.step} title="Quick draft failed" />
        <Banner tone="error">
          <p className="font-semibold">Could not generate a quick draft.</p>
          <p className="mt-1 break-words">{draft.refusalReason ?? "Unknown writer error."}</p>
          <p className="mt-2 text-xs opacity-80">
            Model calls made: {draft.modelCalls} · Attempts: {draft.totalAttempts} · Time: {draft.durationSeconds.toFixed(1)}s
          </p>
        </Banner>
      </section>
    );
  }

  const copyText = [
    draft.headline,
    "",
    "(Quick draft — not independently verified)",
    "",
    ...draft.paragraphs,
    "",
    "Sources:",
    ...draft.sources.map((s) => `[${s.number}] ${s.title} — ${s.url}`),
    ...(!draft.checkerModelId ? ["", INCOMPLETE_CHECK] : []),
    ...(draft.checkItems.length === 0 && draft.checkerModelId ? ["", EMPTY_CHECKS_WARNING] : []),
  ].join("\n");

  const codeCount = draft.checkItems.filter((c) => c.kind === "number_check").length;
  const aiCount = draft.checkItems.filter((c) => c.kind === "checker").length;
  const sourceTierCounts = draft.sources.reduce<Record<string, number>>((acc, s) => {
    acc[s.sourceTier] = (acc[s.sourceTier] ?? 0) + 1;
    return acc;
  }, {});
  const truncatedCount = draft.sources.filter((s) => s.charsSent < s.charsTotal).length;

  return (
    <section id="article" className="scroll-mt-36">
      <SectionHeader
        step={stepHeaderProps.article.step}
        title="Quick draft"
        hint="Review citations and flagged items before publishing."
        right={
          <div className="flex gap-2">
            <CopyButton text={copyText} label="Copy text" />
            <button
              className="btn-soft btn-sm"
              onClick={() => {
                const url = URL.createObjectURL(new Blob([toMarkdown(draft)], { type: "text/markdown" }));
                const a = document.createElement("a");
                a.href = url;
                a.download = `${slug(draft.headline)}.md`;
                a.click();
                URL.revokeObjectURL(url);
              }}
            >
              <Download className="h-3.5 w-3.5" aria-hidden /> Markdown
            </button>
          </div>
        }
      />

      <div className="mb-5 flex items-start gap-3 rounded-2xl border border-amber-500/40 bg-amber-500/[.08] px-4 py-3.5 text-sm text-amber-950 dark:text-amber-200" role="note">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden />
        <p className="leading-relaxed">
          <strong className="font-bold">Not independently verified.</strong> This draft uses your selected sources. Automated checks can miss errors, so compare the text with the original articles.
        </p>
      </div>

      <div className="grid gap-6 xl:grid-cols-5">
        <article className="card relative overflow-hidden p-6 sm:p-10 xl:col-span-3">
          <div className="mb-5 flex flex-wrap gap-2">
            <span className="chip bg-brand-500/15 text-brand-700 ring-1 ring-inset ring-brand-400/30 dark:text-brand-200">
              {titleCase(draft.genre)}
            </span>
            <span className="chip bg-raised text-fg ring-1 ring-inset ring-line">
              <Hash className="h-3 w-3 text-muted" aria-hidden />
              {draft.wordCount} / {draft.targetWords} words
            </span>
            <details className="text-xs text-muted">
              <summary className="px-2 py-1">Generation details</summary>
              <div className="mt-2 flex flex-wrap gap-2">
                <span className="chip bg-raised text-muted ring-1 ring-inset ring-line">
                  <Clock className="h-3 w-3" aria-hidden />
                  {draft.durationSeconds.toFixed(1)}s
                </span>
                <span className="chip bg-raised text-muted ring-1 ring-inset ring-line">
                  <Cpu className="h-3 w-3" aria-hidden />
                  {draft.modelId ?? "Unknown model"}
                </span>
                <span className="chip bg-raised text-muted ring-1 ring-inset ring-line">
                  <Layers className="h-3 w-3" aria-hidden />
                  {draft.modelCalls} model call{draft.modelCalls === 1 ? "" : "s"}
                  {draft.totalAttempts > draft.modelCalls ? ` (${draft.totalAttempts} attempts)` : ""}
                </span>
                {Object.entries(draft.stageSeconds ?? {}).map(([stage, seconds]) => (
                  <span key={stage} className="chip bg-raised text-muted">
                    {titleCase(stage)} · {seconds.toFixed(1)}s
                  </span>
                ))}
              </div>
            </details>
            {draft.expanded && (
              <span className="chip bg-sky-500/15 text-sky-800 ring-1 ring-inset ring-sky-500/30 dark:text-sky-300">
                Expanded
              </span>
            )}
          </div>

          <h3 className="font-serif text-4xl font-semibold leading-[1.1] tracking-tight text-fg">
            {draft.headline}
          </h3>
          <div className="mt-8 space-y-5 font-serif text-[1.15rem] leading-[1.8] text-fg/90">
            {draft.paragraphs.map((p, i) => (
              <p
                key={i}
                className={clsx(
                  i === 0 &&
                    "first-letter:float-left first-letter:mr-3 first-letter:font-serif first-letter:text-6xl first-letter:font-semibold first-letter:leading-[.8] first-letter:text-brand-600 dark:first-letter:text-brand-300",
                )}
              >
                {renderWithCitations(p)}
              </p>
            ))}
          </div>

          <div className="mt-10 border-t border-line pt-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-bold text-fg">Numbered sources</h4>
              <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
                {(["official", "established_news", "exam_prep", "unknown"] as const)
                  .filter((t) => sourceTierCounts[t])
                  .map((t) => (
                    <span key={t} className="inline-flex items-center gap-1">
                      <SourceTierBadge tier={t} />
                      <span>{sourceTierCounts[t]}</span>
                    </span>
                  ))}
              </div>
            </div>
            {truncatedCount > 0 && (
              <p className="mt-2 text-xs text-amber-800 dark:text-amber-300">
                {truncatedCount} source{truncatedCount === 1 ? " was" : "s were"} trimmed before drafting (see per-source character counts below).
              </p>
            )}
            <ol className="mt-3 space-y-3 text-sm">
              {draft.sources.map((s) => (
                <li key={s.id} id={`quick-source-${s.number}`} className="scroll-mt-40 flex items-start gap-3 rounded-xl border border-line bg-raised/30 p-3">
                  <span className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-brand-600/15 font-sans text-xs font-bold text-brand-700 dark:text-brand-300">
                    {s.number}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <a
                        href={s.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 font-semibold text-brand-700 underline-offset-2 hover:underline dark:text-brand-300"
                      >
                        {s.title} <ExternalLink className="h-3 w-3 shrink-0" aria-hidden />
                      </a>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                      <span>{s.publisher}</span>
                      <SourceTierBadge tier={s.sourceTier} label={s.tierLabel} />
                      <span>
                        {s.charsSent < s.charsTotal
                          ? `${s.charsSent.toLocaleString()} of ${s.charsTotal.toLocaleString()} chars sent`
                          : `${s.charsSent.toLocaleString()} chars sent`}
                      </span>
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </article>

        <aside className="space-y-4 xl:col-span-2 xl:sticky xl:top-28 xl:max-h-[calc(100dvh-11rem)] xl:self-start xl:overflow-y-auto xl:pr-1">
          <div className="card p-5">
            <div className="flex items-baseline justify-between gap-2">
              <h4 className="text-sm font-bold text-fg">Check before publishing</h4>
              <span className="text-xs text-muted">
                {draft.checkItems.length} item{draft.checkItems.length === 1 ? "" : "s"}
              </span>
            </div>
            <p className="mt-1 text-xs text-muted">
              {aiCount} AI flag{aiCount === 1 ? "" : "s"} · {codeCount} number flag{codeCount === 1 ? "" : "s"}
              {draft.checkerModelId ? ` · checked by ${draft.checkerModelId}` : ""}
            </p>
            {!draft.checkerModelId && (
              <div className="mt-3"><Banner tone="error">{INCOMPLETE_CHECK}</Banner></div>
            )}
            {draft.checkerFallbackUsed && (
              <div
                className="mt-3 flex items-start gap-2 rounded-xl border border-amber-500/40 bg-amber-500/[.08] p-3 text-xs text-amber-950 dark:text-amber-200"
                role="alert"
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden />
                <p className="leading-snug">
                  <strong>Weaker check:</strong> the primary checker failed, so fallback model{" "}
                  <span className="font-semibold">{draft.checkerModelId ?? "unknown"}</span> was used. Review comparisons and figures carefully.
                </p>
              </div>
            )}
            {draft.checkItems.length === 0 && draft.checkerModelId ? (
              <p className="mt-4 rounded-xl border border-line bg-raised/40 p-3.5 text-sm text-muted">
                {EMPTY_CHECKS_WARNING}
              </p>
            ) : (
              <ul className="mt-4 space-y-3">
                {draft.checkItems.map((item, i) => (
                  <CheckCard key={i} item={item} />
                ))}
              </ul>
            )}
          </div>

          {(draft.expansionAttempted || (draft.missingFacts && draft.missingFacts.length > 0)) && (
            <details className="card p-4 text-sm" open={draft.expanded}>
              <summary className="cursor-pointer font-semibold text-fg">
                Expansion details{" "}
                <span className="font-normal text-muted">
                  ({draft.initialWordCount ?? draft.wordCount} → {draft.wordCount} words)
                </span>
              </summary>
              {draft.expansionReason && (
                <p className="mt-2 text-xs text-muted">{draft.expansionReason}</p>
              )}
              {draft.missingFacts && draft.missingFacts.length > 0 && (
                <ul className="mt-3 list-disc space-y-1.5 pl-5 text-xs text-muted">
                  {draft.missingFacts.map((f, i) => (
                    <li key={i} className="break-words">{f}</li>
                  ))}
                </ul>
              )}
            </details>
          )}

          {draft.warnings.length > 0 && (
            <details className="card p-4 text-sm">
              <summary className="cursor-pointer font-semibold text-fg">
                Notices from the run <span className="font-normal text-muted">({draft.warnings.length})</span>
              </summary>
              <ul className="mt-3 list-disc space-y-1.5 pl-5 text-muted">
                {draft.warnings.map((w, i) => (
                  <li key={i} className="break-words">{w}</li>
                ))}
              </ul>
            </details>
          )}
        </aside>
      </div>
    </section>
  );
}
