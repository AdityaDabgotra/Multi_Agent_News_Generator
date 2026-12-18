"use client";

import clsx from "clsx";
import { FileSearch, Link2, Type } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { FactCheck } from "@/lib/types";
import { Banner, SectionHeader, Spinner } from "./ui";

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
    <div className="space-y-8">
      <div>
        <h1 className="text-3xl font-extrabold tracking-tight text-ink-900 dark:text-white">Fact-check an article</h1>
        <p className="mt-1.5 max-w-2xl text-ink-500 dark:text-ink-400">
          Give a link or paste the text. Meridian picks the main claims and looks for independent evidence for each.
        </p>
      </div>

      {error && <Banner tone="error" onClose={() => setError(null)}>{error}</Banner>}

      <section>
        <SectionHeader title="What should we check?" />
        <form
          className="card space-y-5 p-5 sm:p-6"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !running) void start();
          }}
        >
          <div role="tablist" className="inline-flex rounded-xl bg-ink-100 p-1 dark:bg-ink-800">
            {(
              [
                ["url", "A link", Link2],
                ["text", "Pasted text", Type],
              ] as const
            ).map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={mode === id}
                onClick={() => setMode(id)}
                className={clsx(
                  "flex items-center gap-2 rounded-lg px-4 py-1.5 text-sm font-semibold transition",
                  mode === id ? "bg-white text-brand-700 shadow-sm dark:bg-ink-700 dark:text-white" : "text-ink-500",
                )}
              >
                <Icon className="h-4 w-4" /> {label}
              </button>
            ))}
          </div>

          {mode === "url" ? (
            <div>
              <label htmlFor="fc-url" className="label">Article link</label>
              <input id="fc-url" type="url" className="input !py-3" value={url} placeholder="https://…" onChange={(e) => setUrl(e.target.value)} />
            </div>
          ) : (
            <div>
              <label htmlFor="fc-text" className="label">Article text</label>
              <textarea id="fc-text" rows={9} className="input" value={text} maxLength={60000} placeholder="Paste the full article here (at least a few paragraphs)." onChange={(e) => setText(e.target.value)} />
            </div>
          )}

          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <span className="label">Claims to check</span>
              <div className="inline-flex rounded-xl bg-ink-100 p-1 dark:bg-ink-800" role="radiogroup" aria-label="Claims to check">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    key={n}
                    type="button"
                    role="radio"
                    aria-checked={claims === n}
                    onClick={() => setClaims(n)}
                    className={clsx("min-w-9 rounded-lg px-3 py-1.5 text-sm font-semibold", claims === n ? "bg-white text-brand-700 shadow-sm dark:bg-ink-700 dark:text-white" : "text-ink-500")}
                  >
                    {n}
                  </button>
                ))}
              </div>
            </div>
            <button className="btn-primary !px-6" disabled={!valid || running}>
              {running ? <Spinner /> : <FileSearch className="h-4 w-4" />}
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
            <iframe title="Fact-check report" sandbox="" srcDoc={report} className="h-[70vh] w-full rounded-2xl border border-ink-200 bg-white dark:border-ink-700" />
          ) : null}
          {(running || status.status === "failed") && status.log && (
            <pre className="card max-h-80 overflow-auto whitespace-pre-wrap break-words p-4 font-mono text-xs text-ink-600 dark:text-ink-300">{status.log}</pre>
          )}
        </section>
      )}
    </div>
  );
}
