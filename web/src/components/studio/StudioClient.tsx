"use client";

import { Loader2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { elapsed } from "@/lib/format";
import { useStudio } from "@/lib/useStudio";
import { Banner } from "../ui";
import { ArticleGrid } from "./ArticleGrid";
import { ArticleView } from "./ArticleView";
import { GeneratePanel } from "./GeneratePanel";
import { PitchPanel } from "./PitchPanel";
import { Stepper, type StepStatus } from "./Stepper";
import { TopicForm } from "./TopicForm";

const TASK_TEXT: Record<string, string> = {
  discover: "Scanning the web and reading the articles",
  summarize: "Summarizing the article",
  generate: "Reading each source, cross-checking claims and writing the draft",
  pitch: "Drafting pitches",
};

export function StudioClient() {
  const { state, error, refresh, setError } = useStudio();
  const [topic, setTopic] = useState("");
  const [maxPages, setMaxPages] = useState(3);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [genre, setGenre] = useState("news");
  const [angle, setAngle] = useState("");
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
  const articleDone = pkg !== null && !pkg.refused;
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
        <div className="skeleton h-16" />
        <div className="skeleton h-56" />
      </div>
    );
  }

  const hasArticles = state.articles.length > 0;
  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-3xl font-extrabold tracking-tight text-ink-900 dark:text-white">News Studio</h1>
        <p className="mt-1.5 max-w-2xl text-ink-500 dark:text-ink-400">
          Scan a topic, pick your sources, and get an article whose every claim shows what supports it.
        </p>
      </div>

      <Stepper steps={steps} />

      {shownError && (
        <Banner tone="error" onClose={() => (error ? setError(null) : setDismissed(shownError))}>
          {shownError}
        </Banner>
      )}
      {running && task && (
        <div className="card flex items-center gap-4 border-brand-200 bg-brand-50/60 p-4 dark:border-brand-800 dark:bg-brand-900/20" role="status">
          <Loader2 className="h-5 w-5 shrink-0 animate-spin text-brand-600" aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-ink-900 dark:text-white">{TASK_TEXT[task.kind] ?? "Working"}…</p>
            <p className="text-xs text-ink-500">
              {elapsed(task.seconds)} so far. {task.kind === "generate" ? "This can take a few minutes with a hosted model. You can leave this page open." : ""}
            </p>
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
        <section className="card border-amber-200 bg-amber-50/60 p-5 dark:border-amber-900 dark:bg-amber-950/20" aria-live="polite">
          <h2 className="font-bold text-ink-900 dark:text-white">No usable articles found for “{state.topic}”</h2>
          {state.discoveryWarnings.length > 0 && (
            <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink-600 dark:text-ink-300">
              {state.discoveryWarnings.map((w) => (
                <li key={w} className="break-words">{w}</li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-sm text-ink-500">
            Try a shorter topic or a few keywords (for example “RBI repo rate decision”) instead of a full headline, or scan again for
            more results. Some news sites block automated readers.
          </p>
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
          genre={genre}
          setGenre={setGenre}
          angle={angle}
          setAngle={setAngle}
          busy={running}
          onGenerate={() => start(() => api.generate([...selected], genre, angle))}
        />
      )}

      {kind === "generate" && (
        <div className="space-y-4" aria-busy>
          <div className="skeleton h-10 w-2/3" />
          <div className="skeleton h-72" />
        </div>
      )}

      {pkg && kind !== "generate" && <ArticleView pkg={pkg} />}

      {articleDone && (
        <PitchPanel
          busy={running}
          pitches={state.pitches}
          onPitch={(body) => start(() => api.pitch(body))}
        />
      )}
    </div>
  );
}
