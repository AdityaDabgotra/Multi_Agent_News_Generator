"use client";

import clsx from "clsx";
import { BookOpen, Check, ExternalLink, Sparkles, UserRound } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Article } from "@/lib/types";
import { Banner, Modal, SectionHeader, Spinner } from "../ui";

function Avatar({ name }: { name: string }) {
  const hue = [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 0);
  return (
    <span
      className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-sm font-bold text-white"
      style={{ background: `hsl(${hue} 55% 46%)` }}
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
    <article className={clsx("card flex flex-col p-5 transition animate-rise", selected && "ring-2 ring-brand-500/60")}>
      <div className="flex items-start gap-3">
        <Avatar name={article.publisher} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-semibold text-ink-500">{article.publisher}</p>
          <h3 className="mt-0.5 line-clamp-3 font-serif text-lg font-semibold leading-snug text-ink-900 dark:text-white">{article.title}</h3>
        </div>
        <button
          type="button"
          role="checkbox"
          aria-checked={selected}
          aria-label={`Use "${article.title}" as a source`}
          onClick={toggle}
          className={clsx(
            "grid h-7 w-7 shrink-0 place-items-center rounded-lg border-2 transition",
            selected ? "border-brand-600 bg-brand-600 text-white" : "border-ink-300 text-transparent hover:border-brand-400 dark:border-ink-600",
          )}
        >
          <Check className="h-4 w-4" />
        </button>
      </div>

      <p className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-500">
        <span className="flex items-center gap-1"><UserRound className="h-3.5 w-3.5" />{article.author ?? "Unknown author"}</span>
        <span>{formatDate(article.publishedAt)}</span>
        <span>{article.chars.toLocaleString()} characters</span>
      </p>

      {article.summary ? (
        <div className="mt-4 rounded-xl bg-brand-50/70 p-3.5 text-sm dark:bg-brand-900/20">
          <p className="text-ink-800 dark:text-ink-100">{article.summary}</p>
          {article.keyPoints.length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-ink-600 dark:text-ink-300">
              {article.keyPoints.map((k) => <li key={k}>{k}</li>)}
            </ul>
          )}
        </div>
      ) : null}

      <div className="mt-auto flex flex-wrap gap-2 pt-4">
        <button className="btn-soft !py-2 !text-xs" onClick={summarize} disabled={disabled || summarizing}>
          {summarizing ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
          {article.summary ? "Summarize again" : "Summarize"}
        </button>
        <button className="btn-soft !py-2 !text-xs" onClick={read}>
          <BookOpen className="h-3.5 w-3.5" /> Read full text
        </button>
        <a className="btn-ghost !py-2 !text-xs" href={article.url} target="_blank" rel="noopener noreferrer">
          <ExternalLink className="h-3.5 w-3.5" /> Original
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
        <p className="flex items-center gap-2 text-sm text-ink-500"><Spinner /> Loading…</p>
      ) : (
        <div className="space-y-4 font-serif text-[1.05rem] leading-relaxed text-ink-800 dark:text-ink-100">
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
  return (
    <section id="articles" className="scroll-mt-24">
      <SectionHeader
        step={2}
        title="Choose your sources"
        hint="Tick the articles to use. Claims are cross-checked between the ones you pick."
        right={
          articles.length > 0 && (
            <button className="btn-ghost !py-1.5 !text-xs" onClick={() => setSelected(all ? new Set() : new Set(articles.map((a) => a.id)))}>
              {all ? "Clear selection" : "Select all"}
            </button>
          )
        }
      />
      {loading ? (
        <div className="grid gap-4 md:grid-cols-2" aria-busy>
          {[0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-52" />)}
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
          <summary className="cursor-pointer font-semibold text-ink-600 dark:text-ink-300">
            {notices.length} notice{notices.length === 1 ? "" : "s"} from the scan
          </summary>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-ink-500">
            {notices.map((n) => <li key={n} className="break-words">{n}</li>)}
          </ul>
        </details>
      )}
      <Reader article={reading} onClose={() => setReading(null)} />
    </section>
  );
}
