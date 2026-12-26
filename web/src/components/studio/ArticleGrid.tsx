"use client";

import clsx from "clsx";
import { BookOpen, Check, ExternalLink, Sparkles, UserRound } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Article, SourceTier } from "@/lib/types";
import { stepHeaderProps } from "./steps";
import { Banner, Modal, SectionHeader, Spinner } from "../ui";

const TIER_STYLE: Record<SourceTier, string> = {
  official: "bg-emerald-500/15 text-emerald-800 ring-emerald-500/30 dark:text-emerald-300",
  established_news: "bg-sky-500/15 text-sky-800 ring-sky-500/30 dark:text-sky-300",
  exam_prep: "bg-amber-500/15 text-amber-900 ring-amber-500/30 dark:text-amber-300",
  unknown: "bg-raised text-muted ring-line",
};

const TIER_TEXT: Record<SourceTier, string> = {
  official: "Official",
  established_news: "Established news",
  exam_prep: "Exam prep",
  unknown: "Unknown source",
};

export function SourceTierBadge({ tier, label }: { tier?: SourceTier; label?: string }) {
  const t: SourceTier = tier ?? "unknown";
  return (
    <span className={clsx("chip !py-0.5 text-[11px] ring-1 ring-inset", TIER_STYLE[t])}>
      {label ?? TIER_TEXT[t]}
    </span>
  );
}

function Avatar({ name }: { name: string }) {
  const hue = [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 0);
  return (
    <span
      className="grid h-11 w-11 shrink-0 place-items-center rounded-xl font-serif text-lg font-semibold text-white shadow-sm"
      style={{ background: `linear-gradient(135deg, hsl(${hue} 62% 52%), hsl(${(hue + 40) % 360} 60% 38%))` }}
      aria-hidden
    >
      {name.replace(/^www\./, "").slice(0, 1).toUpperCase()}
    </span>
  );
}

function ArticleCard({
  article,
  selected,
  toggle,
  summarize,
  summarizing,
  read,
  disabled,
}: {
  article: Article;
  selected: boolean;
  toggle: () => void;
  summarize: () => void;
  summarizing: boolean;
  read: () => void;
  disabled: boolean;
}) {
  return (
    <article
      className={clsx(
        "card flex animate-rise flex-col p-5 transition duration-300",
        selected ? "border-brand-500/70 shadow-glow" : "hover:border-brand-400/40",
      )}
    >
      <div className="flex items-start gap-3.5">
        <Avatar name={article.publisher} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="truncate text-xs font-semibold uppercase tracking-wider text-muted">{article.publisher}</p>
            <SourceTierBadge tier={article.sourceTier} label={article.tierLabel} />
          </div>
          <h3 className="mt-1 line-clamp-3 font-serif text-xl font-semibold leading-snug tracking-tight text-fg">{article.title}</h3>
        </div>
        <button
          type="button"
          role="checkbox"
          aria-checked={selected}
          aria-label={`Use "${article.title}" as a source`}
          onClick={toggle}
          className={clsx(
            "grid h-8 w-8 shrink-0 place-items-center rounded-lg border-2 transition duration-200",
            selected ? "border-brand-600 bg-brand-600 text-white" : "border-line text-transparent hover:border-brand-400",
          )}
        >
          <Check className="h-4 w-4" aria-hidden />
        </button>
      </div>

      <p className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span className="flex items-center gap-1.5"><UserRound className="h-3.5 w-3.5" aria-hidden />{article.author ?? "Unknown author"}</span>
        <span>{formatDate(article.publishedAt)}</span>
        <span>{article.chars.toLocaleString()} characters</span>
      </p>

      {article.summary ? (
        <div className="mt-4 rounded-xl border border-brand-400/20 bg-brand-500/[.07] p-4 text-sm">
          <p className="mb-1.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-brand-600 dark:text-brand-300">
            <Sparkles className="h-3.5 w-3.5" aria-hidden /> Summary
          </p>
          <p className="leading-relaxed text-fg">{article.summary}</p>
          {article.keyPoints.length > 0 && (
            <ul className="mt-3 list-disc space-y-1 pl-5 leading-relaxed text-muted marker:text-brand-400">
              {article.keyPoints.map((k) => <li key={k}>{k}</li>)}
            </ul>
          )}
        </div>
      ) : null}

      <div className="mt-auto flex flex-wrap gap-2 pt-5">
        <button className="btn-soft btn-sm" onClick={summarize} disabled={disabled || summarizing}>
          {summarizing ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" aria-hidden />}
          {article.summary ? "Summarize again" : "Summarize"}
        </button>
        <button className="btn-soft btn-sm" onClick={read}>
          <BookOpen className="h-3.5 w-3.5" aria-hidden /> Read full text
        </button>
        <a className="btn-ghost btn-sm" href={article.url} target="_blank" rel="noopener noreferrer">
          <ExternalLink className="h-3.5 w-3.5" aria-hidden /> Original
        </a>
      </div>
    </article>
  );
}

function Reader({ article, onClose }: { article: Article | null; onClose: () => void }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setText(null);
    setError(null);
    if (!article) return;
    let live = true;
    api.articleText(article.id)
      .then((r) => live && setText(r.text))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : "Could not load the article."));
    return () => {
      live = false;
    };
  }, [article]);
  return (
    <Modal
      open={article !== null}
      onClose={onClose}
      title={article?.title ?? ""}
      subtitle={article ? `${article.author ?? "Unknown author"} · ${article.publisher} · ${formatDate(article.publishedAt)}` : undefined}
    >
      {error ? <Banner tone="error">{error}</Banner> : text === null ? (
        <div className="space-y-3" aria-busy>
          <p className="flex items-center gap-2 text-sm text-muted"><Spinner /> Loading…</p>
          <div className="skeleton h-4 w-full" /><div className="skeleton h-4 w-11/12" /><div className="skeleton h-4 w-9/12" />
        </div>
      ) : (
        <div className="mx-auto max-w-prose space-y-5 font-serif text-[1.1rem] leading-[1.8] text-fg/90">
          {text.split(/\n{2,}/).map((p, i) => <p key={i} className="whitespace-pre-line">{p}</p>)}
        </div>
      )}
    </Modal>
  );
}

export function ArticleGrid({
  articles,
  notices,
  selected,
  setSelected,
  summarizingId,
  onSummarize,
  busy,
  loading,
}: {
  articles: Article[];
  notices: string[];
  selected: Set<string>;
  setSelected: (s: Set<string>) => void;
  summarizingId: string | null;
  onSummarize: (id: string) => void;
  busy: boolean;
  loading: boolean;
}) {
  const [reading, setReading] = useState<Article | null>(null);
  if (!loading && articles.length === 0) return null;
  const all = selected.size === articles.length;
  const tierCounts = articles.reduce<Record<SourceTier, number>>(
    (acc, a) => {
      const t: SourceTier = a.sourceTier ?? "unknown";
      acc[t] += 1;
      return acc;
    },
    { official: 0, established_news: 0, exam_prep: 0, unknown: 0 },
  );
  return (
    <section id="articles" className="scroll-mt-36">
      <SectionHeader
        {...stepHeaderProps.articles}
        right={
          articles.length > 0 && (
            <div className="flex items-center gap-3">
              <span className="chip bg-brand-500/15 text-brand-700 ring-1 ring-inset ring-brand-400/30 dark:text-brand-200">{selected.size} of {articles.length} selected</span>
              <button className="btn-outline btn-sm" onClick={() => setSelected(all ? new Set() : new Set(articles.map((a) => a.id)))}>
                {all ? "Clear selection" : "Select all"}
              </button>
            </div>
          )
        }
      />
      {!loading && articles.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-muted">
          <span className="font-semibold text-fg">Source types:</span>
          {(["official", "established_news", "exam_prep", "unknown"] as const)
            .filter((t) => tierCounts[t] > 0)
            .map((t) => (
              <span key={t} className="inline-flex items-center gap-1.5">
                <SourceTierBadge tier={t} />
                <span>{tierCounts[t]}</span>
              </span>
            ))}
        </div>
      )}
      {loading ? (
        <div className="grid gap-4 md:grid-cols-2" aria-busy>
          {[0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-56 !rounded-2xl" />)}
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {articles.map((a) => (
            <ArticleCard
              key={a.id}
              article={a}
              selected={selected.has(a.id)}
              toggle={() => {
                const next = new Set(selected);
                if (!next.delete(a.id)) next.add(a.id);
                setSelected(next);
              }}
              summarize={() => onSummarize(a.id)}
              summarizing={summarizingId === a.id}
              read={() => setReading(a)}
              disabled={busy}
            />
          ))}
        </div>
      )}
      {notices.length > 0 && !loading && (
        <details className="card mt-4 p-4 text-sm">
          <summary className="cursor-pointer font-semibold text-fg">
            {notices.length} notice{notices.length === 1 ? "" : "s"} from the scan
          </summary>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-muted">
            {notices.map((n) => <li key={n} className="break-words">{n}</li>)}
          </ul>
        </details>
      )}
      <Reader article={reading} onClose={() => setReading(null)} />
    </section>
  );
}
