"use client";

import { ArrowLeft, ArrowRight, RefreshCw, SearchX } from "lucide-react";
import { useEffect, useRef, useState } from "react";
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
import { Stepper, stages } from "./Stepper";
import { TopicForm } from "./TopicForm";

const tasks: Record<string,string> = {
  discover: "Scanning the web and reading articles",
  summarize: "Summarizing the article",
  generate: "Drafting from your selected sources",
  pitch: "Preparing your pitches",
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
  const [stage,setStage] = useState(0);
  const [pending,setPending] = useState(false);
  const [actionError,setActionError] = useState("");
  const [dismissed,setDismissed] = useState("");
  const seen = useRef<string | undefined>(undefined);
  const previousTask = useRef<string | null>(null);
  const task = state?.task;
  const running = task?.state === "running";
  const busy = running || pending;
  const kind = running ? task.kind : null;
  const hasArticles = !!state?.articles.length;
  const result = state?.quickDraft ?? state?.package;
  const ready = !!result && !result.refused;
  const available = [true, hasArticles || kind === "discover", hasArticles && selected.size > 0, !!result, ready];
  const active = available[stage] ? stage : 0;

  function go(index:number) {
    setStage(index);
    window.scrollTo({top:0});
  }

  useEffect(() => {
    if (!state) return;
    const key = JSON.stringify(state.articles.map(a => a.id));
    const initial = seen.current === undefined;
    const finished = !kind && previousTask.current && state.task?.state !== "error";
    if (initial) {
      setTopic(current => current || state.topic);
      setMode(state.mode ?? "quick");
      setStage(result ? 3 : hasArticles ? 1 : 0);
    }
    if (key !== seen.current || (finished && previousTask.current === "discover")) {
      seen.current = key;
      const ids = state.articles.map(a => a.id);
      const saved = new Set(state.selectedIds);
      const retained = ids.filter(id => saved.has(id));
      setSelected(new Set(initial && retained.length ? retained : ids));
    }
    if (finished) {
      if (previousTask.current === "discover") go(hasArticles ? 1 : 0);
      if (previousTask.current === "generate" && result) go(3);
      if (previousTask.current === "pitch" && ready) go(4);
    }
    previousTask.current = kind;
  }, [state,kind,result,hasArticles,ready]);

  async function start(name:string, fn: () => Promise<unknown>) {
    if (busy) return;
    setActionError("");
    setDismissed("");
    setPending(true);
    if (name !== "summarize") window.scrollTo({top:0});
    try {
      await fn();
      previousTask.current = name;
      await refresh();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setPending(false);
    }
  }

  const taskError = task?.state === "error" ? task.error : "";
  const problem = error || actionError || (taskError !== dismissed && taskError);
  const next = active + 1;
  const previous = active > 0 ? available.lastIndexOf(true, active - 1) : 0;

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[200px_minmax(0,1fr)] lg:gap-12">
      <Stepper active={active} available={available} complete={[hasArticles,!!selected.size,ready,ready,!!state?.pitches.length]} go={go} />
      <div className="min-w-0 space-y-5">
        {problem && <Banner tone="error" onClose={() => {setError(null); setActionError(""); setDismissed(taskError || "");}}>
          {problem}
          {error && <button className="ml-2 inline-flex items-center gap-1 underline" onClick={() => void refresh()}><RefreshCw size={14}/>Retry</button>}
        </Banner>}
        {running && (
          <div className="card relative flex items-center gap-4 overflow-hidden p-5" role="status">
            <Spinner className="h-6 w-6 text-accent" />
            <div className="flex-1 text-sm">
              <p className="font-semibold">{task.kind === "generate" && mode === "deep" ? "Comparing sources and checking claims" : tasks[task.kind] ?? "Working"}…</p>
              <p className="mt-1 text-xs text-muted">{elapsed(task.seconds)} elapsed</p>
            </div>
            <div aria-hidden className="absolute inset-x-0 bottom-0 h-1 bg-raised">
              <div className="h-full w-1/3 animate-indeterminate bg-gradient-to-r from-brand-500 to-sky-400" />
            </div>
          </div>
        )}
        {!busy && state?.message && !problem && <Banner tone="success">{state.message}</Banner>}
        <div key={active} className="animate-rise">
          {active === 0 && <>
            {state?.topic && !hasArticles && !busy && (
              <div className="card mb-5 flex gap-4 border-amber-500/40 bg-amber-500/[.06] p-5">
                <SearchX className="text-amber-500" />
                <div>
                  <h2 className="font-semibold">No usable articles found for “{state.topic}”</h2>
                  <p className="mt-1 text-sm text-muted">Try fewer keywords or increase the article limit.</p>
                  {state.discoveryWarnings.map(w => <p key={w} className="mt-2 break-words text-xs text-muted">{w}</p>)}
                </div>
              </div>
            )}
            <TopicForm topic={topic} setTopic={setTopic} maxPages={maxPages} setMaxPages={setMaxPages}
              busy={busy} onScan={() => void start("discover", () => api.discover(topic.trim(), maxPages))} />
          </>}
          {active === 1 && state && (
            <ArticleGrid articles={state.articles} notices={state.discoveryWarnings} selected={selected} setSelected={setSelected}
              summarizingId={kind === "summarize" ? summarizingId : null}
              onSummarize={id => {setSummarizingId(id); void start("summarize", () => api.summarize(id));}}
              busy={busy} loading={kind === "discover"} />
          )}
          {active === 2 && <GeneratePanel count={selected.size} mode={mode} setMode={setMode} genre={genre} setGenre={setGenre}
            angle={angle} words={words} setWords={setWords} setAngle={setAngle} busy={busy}
            onGenerate={() => void start("generate", () => api.generate([...selected],genre,angle,words,mode))} />}
          {active === 3 && (state?.quickDraft ? <QuickDraftView draft={state.quickDraft}/> : state?.package ? <ArticleView pkg={state.package}/> : null)}
        </div>
        {ready && state && (
          <div hidden={active !== 4} className="animate-rise">
            <PitchPanel busy={busy} pitches={state.pitches} isQuickDraft={!!state.quickDraft}
              onPitch={body => void start("pitch", () => api.pitch(body))} />
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3">
          {active > 0 && <button className="btn-ghost" onClick={() => go(previous)}><ArrowLeft size={15}/>{stages[previous]?.label}</button>}
          {available[next] && (
            <button className={active === 1 || active === 3 ? "btn-primary btn-lg ml-auto" : "btn-outline ml-auto"}
              onClick={() => go(next)}>
              {["View sources","Set up draft","View last article","Prepare pitches"][active]} <ArrowRight size={16}/>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
