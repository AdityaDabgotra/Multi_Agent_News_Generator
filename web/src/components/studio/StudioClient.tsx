"use client";

import { SearchX } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { elapsed } from "@/lib/format";
import type { GenerateMode } from "@/lib/types";
import { useStudio } from "@/lib/useStudio";
import { Banner, Spinner } from "../ui";
import { ArticleGrid } from "./ArticleGrid";
import { ArticleView } from "./ArticleView";
import { GeneratePanel } from "./GeneratePanel";
import { PitchPanel } from "./PitchPanel";
import { QuickDraftView } from "./QuickDraftView";
import { Stepper, type StepStatus } from "./Stepper";
import { TopicForm } from "./TopicForm";

const TASK_TEXT: Record<string, string> = {
  discover: "Scanning the web and reading the articles",
  summarize: "Summarizing the article",
  generate: "Drafting the article from your selected sources",
  pitch: "Drafting pitches",
};

export function StudioClient() {
  const { state, error, refresh, setError } = useStudio();
  const [topic, setTopic] = useState("");
  const [maxPages, setMaxPages] = useState(3);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [mode, setMode] = useState<GenerateMode>("quick");
  const [genre, setGenre] = useState("news");
  const [angle, setAngle] = useState("");
  const [words, setWords] = useState(200);
  const [summarizingId, setSummarizingId] = useState<string | null>(null);
  const seen = useRef<string>("");

  // Start from the topic the server remembers; select every new article once.
  useEffect(() => {
    if (state && topic === "" && state.topic) setTopic(state.topic);
  }, [state, topic]);
  useEffect(() => {
    if (!state) return;
    const key = state.articles.map((a) => a.id).join(",");
    if (key !== seen.current) {
      seen.current = key;
      setSelected(new Set(state.articles.map((a) => a.id)));
    }
  }, [state]);

  const task = state?.task ?? null;
  const running = task?.state === "running";
  const kind = running ? task.kind : null;

  // A finished task with an error is shown once, then forgotten.
  const [dismissed, setDismissed] = useState<string>("");
  const taskError = task?.state === "error" && task.error ? task.error : null;
  const shownError = error ?? (taskError && taskError !== dismissed ? taskError : null);

  async function start(fn: () => Promise<unknown>) {
    setError(null);
    setDismissed("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
    await refresh();
  }

  const pkg = state?.package ?? null;
  const quickDraft = state?.quickDraft ?? null;
  const articleDone = (quickDraft !== null && !quickDraft.refused) || (pkg !== null && !pkg.refused);
  const isQuickResult = quickDraft !== null && !quickDraft.refused;
  const steps = useMemo(() => {
    const hasArticles = (state?.articles.length ?? 0) > 0;
    const flags = [hasArticles, hasArticles && selected.size > 0 && articleDone, articleDone, articleDone, (state?.pitches.length ?? 0) > 0];
    const firstTodo = [hasArticles, articleDone, articleDone, (state?.pitches.length ?? 0) > 0].findIndex((f) => !f);
    const labels: [string, string][] = [["scan", "Scan"], ["articles", "Sources"], ["generate", "Generate"], ["article", "Article"], ["pitch", "Pitch"]];
    return labels.map(([id, label], i): { id: string; label: string; status: StepStatus } => ({
      id,
      label,
      status: i === 1 ? (articleDone ? "done" : hasArticles ? "current" : "todo") : flags[i] ? "done" : i === (firstTodo === -1 ? 4 : firstTodo + (firstTodo >= 1 ? 1 : 0)) ? "current" : "todo",
    }));
  }, [state, selected, articleDone]);

  if (!state) {
    return (
      <div className="space-y-6" aria-busy>
        {error ? <Banner tone="error">{error}</Banner> : null}
        <div className="skeleton h-24 !rounded-2xl" />
        <div className="skeleton h-14 !rounded-2xl" />
        <div className="skeleton h-72 !rounded-2xl" />
      </div>
    );
  }

  const hasArticles = state.articles.length > 0;
  return (
    <div className="space-y-12">
      <header className="animate-rise">
        <p className="eyebrow">Newsroom</p>
        <h1 className="mt-4 font-serif text-4xl font-semibold tracking-tight text-fg sm:text-5xl">News Studio</h1>
        <p className="mt-3 max-w-2xl text-lg leading-relaxed text-muted">
          Scan a topic, pick your sources, and generate either a fast Quick draft (not independently verified) or a Deep verify article.
        </p>
      </header>

      <Stepper steps={steps} />

      {shownError && (
        <div className="fixed inset-x-4 bottom-4 z-50 mx-auto max-w-xl rounded-2xl bg-raised shadow-glow">
          <Banner tone="error" onClose={() => (error ? setError(null) : setDismissed(shownError))}>
            {shownError}
          </Banner>
        </div>
      )}
      {running && task && (
        <div className="card relative overflow-hidden border-brand-400/40 p-5 shadow-glow" role="status">
          <div className="flex items-center gap-4">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-brand-500/15 text-brand-600 dark:text-brand-300">
              <Spinner className="h-5 w-5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-fg">
                {task.kind === "generate" && mode === "deep"
                  ? "Reading each source, cross-checking claims and writing the draft"
                  : TASK_TEXT[task.kind] ?? "Working"}…
              </p>
              <p className="text-xs text-muted">
                {elapsed(task.seconds)} so far.{" "}
                {task.kind === "generate"
                  ? mode === "quick"
                    ? "Quick draft uses up to 4 model calls."
                    : "This can take a few minutes with a hosted model. You can leave this page open."
                  : ""}
              </p>
            </div>
          </div>
          <div aria-hidden className="absolute inset-x-0 bottom-0 h-1 overflow-hidden bg-raised">
            <div className="h-full w-1/3 animate-indeterminate rounded-full bg-gradient-to-r from-brand-500 to-sky-400" />
          </div>
        </div>
      )}
      {!running && state.message && !shownError && <Banner tone="success">{state.message}</Banner>}

      <TopicForm
        topic={topic}
        setTopic={setTopic}
        maxPages={maxPages}
        setMaxPages={setMaxPages}
        busy={running}
        onScan={() => start(() => api.discover(topic, maxPages))}
      />

      {state.topic !== "" && !hasArticles && kind !== "discover" && (
        <section className="card flex gap-4 border-amber-500/40 bg-amber-500/[.06] p-6" aria-live="polite">
          <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300"><SearchX className="h-5 w-5" aria-hidden /></span>
          <div>
            <h2 className="font-serif text-xl font-semibold text-fg">No usable articles found for “{state.topic}”</h2>
            {state.discoveryWarnings.length > 0 && (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-muted">
                {state.discoveryWarnings.map((w) => (
                  <li key={w} className="break-words">{w}</li>
                ))}
              </ul>
            )}
            <p className="mt-3 text-sm leading-relaxed text-muted">
              Try a shorter topic or a few keywords (for example “RBI repo rate decision”) instead of a full headline, or scan again for
              more results. Some news sites block automated readers.
            </p>
          </div>
        </section>
      )}

      <ArticleGrid
        articles={state.articles}
        notices={state.discoveryWarnings}
        selected={selected}
        setSelected={setSelected}
        summarizingId={kind === "summarize" ? summarizingId : null}
        onSummarize={(id) => {
          setSummarizingId(id);
          void start(() => api.summarize(id));
        }}
        busy={running}
        loading={kind === "discover"}
      />

      {hasArticles && (
        <GeneratePanel
          count={selected.size}
          mode={mode}
          setMode={setMode}
          genre={genre}
          setGenre={setGenre}
          angle={angle}
          words={words}
          setWords={setWords}
          setAngle={setAngle}
          busy={running}
          onGenerate={() => start(() => api.generate([...selected], genre, angle, words, mode))}
        />
      )}

      {kind === "generate" && (
        <div className="space-y-4" aria-busy>
          <div className="skeleton h-12 w-2/3" />
          <div className="skeleton h-80 !rounded-2xl" />
        </div>
      )}

      {quickDraft && kind !== "generate" && <QuickDraftView draft={quickDraft} />}
      {!quickDraft && pkg && kind !== "generate" && <ArticleView pkg={pkg} />}

      {articleDone && (
        <PitchPanel
          busy={running}
          pitches={state.pitches}
          isQuickDraft={isQuickResult}
          onPitch={(body) => start(() => api.pitch(body))}
        />
      )}
    </div>
  );
}
