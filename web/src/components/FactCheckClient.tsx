"use client";

import { Files, FileSearch, Link2, ListChecks, ShieldCheck, Type } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { FactCheck } from "@/lib/types";
import { Banner, SectionHeader, Segmented, Spinner } from "./ui";

export function FactCheckClient() {
  const [mode, setMode] = useState<"url" | "text">("url");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [claims, setClaims] = useState(3);
  const [status, setStatus] = useState<FactCheck>({ status: "idle" });
  const [report, setReport] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Ignore requests that finish after a new submission or after leaving the page.
  const generation = useRef(0);
  const cancelPoll = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    generation.current++;
  }, []);
  const poll = useCallback(async (id: number) => {
    try {
      const next = await api.factcheck();
      if (generation.current !== id) return;
      setStatus(next);
      setError(null);
      if (next.status === "done" && next.hasReport) {
        const { html } = await api.factcheckReport();
        if (generation.current === id) setReport(html);
      }
      if (next.status === "running") timer.current = setTimeout(() => void poll(id), 2000);
    } catch (e) {
      if (generation.current !== id) return;
      setError(e instanceof Error ? e.message : "Something went wrong.");
      timer.current = setTimeout(() => void poll(id), 5000);
    }
  }, []);

  useEffect(() => {
    void poll(++generation.current);
    return cancelPoll;
  }, [poll, cancelPoll]);

  const [submitting,setSubmitting] = useState(false);
  const running = submitting || status.status === "running";
  const valid = mode === "url" ? /^https?:\/\/\S+$/i.test(url.trim()) : text.trim().length >= 200;

  async function start() {
    setError(null);
    setReport(null);
    cancelPoll();
    const id = generation.current;
    setSubmitting(true);
    try {
      await api.startFactcheck(mode === "url" ? url.trim() : "", mode === "text" ? text.trim() : "", claims);
      if (generation.current === id) await poll(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-8">
      <header className="animate-rise">
        <p className="eyebrow"><ShieldCheck size={17}/> Verification</p>
        <h1 className="mt-3 text-4xl font-semibold tracking-[-.05em] sm:text-5xl">Fact-check an article</h1>
        <p className="mt-3 leading-relaxed text-muted">Compare key claims with independent reporting and review the evidence.</p>
      </header>
      {error && <Banner tone="error" onClose={() => setError(null)}>{error}</Banner>}
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_280px]">
        <form className="card min-w-0 animate-rise space-y-6 p-5 sm:p-8"
          onSubmit={e => { e.preventDefault(); if (valid && !running) void start(); }}>
          <Segmented label="Article format" value={mode} onChange={setMode} options={[
            {value:"url",label:<span className="flex items-center gap-2"><Link2 size={16} aria-hidden /> URL</span>},
            {value:"text",label:<span className="flex items-center gap-2"><Type size={16} aria-hidden /> Text</span>},
          ]}/>
          {mode === "url" ? (
            <div className="animate-fade">
              <label htmlFor="fc-url" className="label">Article URL</label>
              <input id="fc-url" type="url" className="input !min-h-14 sm:!text-base" value={url} placeholder="https://example.com/story" onChange={e => setUrl(e.target.value)} />
              <p className="mt-2 text-xs text-muted">{url && !valid ? "Include https:// or http:// in the address." : "Use a public link. For paywalled articles, paste the text instead."}</p>
            </div>
          ) : (
            <div className="animate-fade">
              <label htmlFor="fc-text" className="label">Article text</label>
              <textarea id="fc-text" rows={9} className="input leading-relaxed" value={text} maxLength={60000} placeholder="Paste at least 200 characters…" onChange={e => setText(e.target.value)} />
              <p className="mt-1.5 text-xs text-muted">{valid ? text.trim().length.toLocaleString() + " characters" : (200-text.trim().length) + " more characters needed"}</p>
              <div className="mt-2 h-1 overflow-hidden rounded-full bg-line"><div className="h-full bg-brand-500 transition-all" style={{width:Math.min(text.trim().length / 2,100)+"%"}}/></div>
            </div>
          )}
          <div className="flex flex-wrap items-end justify-between gap-5 border-t border-line pt-6">
            <div>
              <span className="label">Claims to check</span>
              <Segmented label="Claims to check" value={claims} onChange={setClaims} options={[1,2,3,4,5].map(value => ({value}))}/>
            </div>
            <button className="btn-primary btn-lg w-full sm:w-auto" disabled={!valid || running}>
              {running ? <Spinner /> : <FileSearch size={17} aria-hidden />}
              {running ? "Checking…" : "Check article"}
            </button>
          </div>
        </form>
        <aside className="animate-rise p-2 lg:p-4">
          <h2 className="mb-5 text-lg font-semibold">Inside the report</h2>
          {([
            [ListChecks,"Key claims","Statements that can be checked against other sources."],
            [Files,"Source excerpts","Passages that support or challenge each claim."],
            [ShieldCheck,"Verdicts","How strongly the evidence supports each statement."],
          ] as const).map(([Icon,title,copy]) => {
            return <div key={title} className="mb-5 flex gap-3">
              <Icon size={18} className="mt-0.5 text-accent" aria-hidden />
              <div><p className="text-sm font-semibold">{title}</p><p className="mt-1 text-sm leading-relaxed text-muted">{copy}</p></div>
            </div>;
          })}
        </aside>
      </div>

      {status.status !== "idle" && (
        <section className="animate-rise space-y-4">
          <SectionHeader title={running ? "Checking claims…" : status.status === "done" ? "Verification report" : "Check incomplete"} hint={status.source} />
          {running && (
            <div className="card overflow-hidden">
              <p role="status" className="p-4 text-sm">This can take a few minutes. Progress updates automatically.</p>
              <div className="h-1 w-1/3 animate-indeterminate bg-brand-500" />
            </div>
          )}
          {status.status === "failed" && <Banner tone="error">Meridian could not generate a report. Check the log for details.</Banner>}
          {report && (
            <div className="card overflow-hidden p-1.5">
              <iframe title="Fact-check report" sandbox="" srcDoc={report} className="h-[72vh] w-full rounded-xl bg-white" />
            </div>
          )}
          {(running || status.status === "failed") && status.log && (
            <pre className="card max-h-80 overflow-auto whitespace-pre-wrap break-words p-4 font-mono text-xs leading-relaxed text-muted">{status.log}</pre>
          )}
        </section>
      )}
    </div>
  );
}
