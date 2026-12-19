"use client";

import { FileSearch, Link2, Type } from "lucide-react";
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

  const poll = useCallback(async () => {
    try {
      const next = await api.factcheck();
      setStatus(next);
      if (next.status === "done" && next.hasReport) {
        setReport((await api.factcheckReport()).html);
      }
      if (next.status === "running") timer.current = setTimeout(poll, 2000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  }, []);

  useEffect(() => {
    void poll();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [poll]);

  const running = status.status === "running";
  const valid = mode === "url" ? /^https?:\/\/\S+$/i.test(url.trim()) : text.trim().length >= 200;

  async function start() {
    setError(null);
    setReport(null);
    try {
      await api.startFactcheck(mode === "url" ? url.trim() : "", mode === "text" ? text.trim() : "", claims);
      await poll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  }

  return (
    <div className="space-y-10">
      <header className="animate-rise">
        <p className="eyebrow">Verification</p>
        <h1 className="mt-4 font-serif text-4xl font-semibold tracking-tight text-fg sm:text-5xl">Fact-check an article</h1>
        <p className="mt-3 max-w-2xl text-lg leading-relaxed text-muted">
          Give a link or paste the text. Meridian picks the main claims and looks for independent evidence for each.
        </p>
      </header>

      {error && <Banner tone="error" onClose={() => setError(null)}>{error}</Banner>}

      <section>
        <SectionHeader title="What should we check?" />
        <form
          className="card space-y-6 p-5 sm:p-7"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !running) void start();
          }}
        >
          <Segmented
            label="What to check"
            value={mode}
            onChange={setMode}
            options={[
              { value: "url", label: <span className="flex items-center gap-2"><Link2 className="h-4 w-4" aria-hidden /> A link</span> },
              { value: "text", label: <span className="flex items-center gap-2"><Type className="h-4 w-4" aria-hidden /> Pasted text</span> },
            ]}
          />

          {mode === "url" ? (
            <div>
              <label htmlFor="fc-url" className="label">Article link</label>
              <div className="group relative">
                <Link2 className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-muted transition group-focus-within:text-brand-500" aria-hidden />
                <input id="fc-url" type="url" className="input !min-h-14 !rounded-2xl !pl-12 text-base" value={url} placeholder="https://…" onChange={(e) => setUrl(e.target.value)} />
              </div>
            </div>
          ) : (
            <div>
              <label htmlFor="fc-text" className="label">Article text</label>
              <textarea id="fc-text" rows={9} className="input leading-relaxed" value={text} maxLength={60000} placeholder="Paste the full article here (at least a few paragraphs)." onChange={(e) => setText(e.target.value)} />
              <p className="mt-1.5 text-xs text-muted">{text.trim().length < 200 ? `${Math.max(0, 200 - text.trim().length)} more characters needed.` : `${text.trim().length.toLocaleString()} characters.`}</p>
            </div>
          )}

          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <span className="label">Claims to check</span>
              <Segmented label="Claims to check" value={claims} onChange={setClaims} options={[1, 2, 3, 4, 5].map((n) => ({ value: n }))} />
            </div>
            <button className="btn-primary btn-lg" disabled={!valid || running}>
              {running ? <Spinner /> : <FileSearch className="h-4 w-4" aria-hidden />}
              {running ? "Checking…" : "Check article"}
            </button>
          </div>
        </form>
      </section>

      {status.status !== "idle" && (
        <section className="space-y-4">
          <SectionHeader title={running ? "Checking…" : status.status === "done" ? "Report" : "The check did not finish"} hint={status.source} />
          {running && (
            <Banner>This takes a few minutes. You can leave this page open; progress updates by itself.</Banner>
          )}
          {status.status === "failed" && <Banner tone="error">No report was made. The log below shows why.</Banner>}
          {report ? (
            // The report is generated from web pages, so it runs in a sandbox with no scripts.
            <div className="card overflow-hidden p-1.5 shadow-lift">
              <iframe title="Fact-check report" sandbox="" srcDoc={report} className="h-[72vh] w-full rounded-xl bg-white" />
            </div>
          ) : null}
          {(running || status.status === "failed") && status.log && (
            <pre className="card max-h-80 overflow-auto whitespace-pre-wrap break-words p-4 font-mono text-xs leading-relaxed text-muted">{status.log}</pre>
          )}
        </section>
      )}
    </div>
  );
}
