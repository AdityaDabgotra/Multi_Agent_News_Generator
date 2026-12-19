"use client";

import clsx from "clsx";
import { Search } from "lucide-react";
import { SectionHeader, Spinner } from "../ui";

export function TopicForm({
  topic,
  setTopic,
  maxPages,
  setMaxPages,
  busy,
  onScan,
}: {
  topic: string;
  setTopic: (v: string) => void;
  maxPages: number;
  setMaxPages: (n: number) => void;
  busy: boolean;
  onScan: () => void;
}) {
  const valid = topic.trim().length >= 3;
  return (
    <section id="scan" className="scroll-mt-24">
      <SectionHeader step={1} title="Scan the web" hint="Enter a topic and Meridian will find full articles about it." />
      <form
        className="card space-y-5 p-5 sm:p-6"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid && !busy) onScan();
        }}
      >
        <div>
          <label htmlFor="topic" className="label">Topic</label>
          <div className="relative">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" aria-hidden />
            <input
              id="topic"
              className="input !pl-10 !py-3 text-base"
              value={topic}
              maxLength={200}
              placeholder="e.g. RBI repo rate decision"
              onChange={(e) => setTopic(e.target.value)}
            />
          </div>
          <p className="mt-1.5 text-xs text-ink-500">A short topic or a few keywords works better than a whole headline.</p>
        </div>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <span className="label">How many articles</span>
            <div role="radiogroup" aria-label="Number of articles" className="inline-flex rounded-xl bg-ink-100 p-1 dark:bg-ink-800">
              {[2, 3, 4, 6, 8].map((n) => (
                <button
                  key={n}
                  type="button"
                  role="radio"
                  aria-checked={maxPages === n}
                  onClick={() => setMaxPages(n)}
                  className={clsx(
                    "min-w-10 rounded-lg px-3 py-1.5 text-sm font-semibold transition",
                    maxPages === n ? "bg-white text-brand-700 shadow-sm dark:bg-ink-700 dark:text-white" : "text-ink-500",
                  )}
                >
                  {n}
                </button>
              ))}
            </div>
          </div>
          <button className="btn-primary !px-6" disabled={!valid || busy}>
            {busy ? <Spinner /> : <Search className="h-4 w-4" />}
            {busy ? "Scanning…" : "Scan for news"}
          </button>
        </div>
      </form>
    </section>
  );
}
