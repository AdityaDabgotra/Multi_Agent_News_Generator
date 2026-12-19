"use client";

import { Search } from "lucide-react";
import { stepHeaderProps } from "./steps";
import { SectionHeader, Segmented, Spinner } from "../ui";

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
    <section id="scan" className="scroll-mt-36">
      <SectionHeader {...stepHeaderProps.scan} />
      <form
        className="card space-y-6 p-5 sm:p-7"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid && !busy) onScan();
        }}
      >
        <div>
          <label htmlFor="topic" className="label">Topic</label>
          <div className="group relative">
            <Search className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-muted transition group-focus-within:text-brand-500" aria-hidden />
            <input
              id="topic"
              className="input !min-h-14 !rounded-2xl !pl-12 text-base sm:text-lg"
              value={topic}
              maxLength={200}
              placeholder="e.g. RBI repo rate decision"
              onChange={(e) => setTopic(e.target.value)}
            />
          </div>
          <p className="mt-2 text-xs text-muted">A short topic or a few keywords works better than a whole headline.</p>
        </div>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <span className="label">How many articles</span>
            <Segmented label="Number of articles" value={maxPages} onChange={setMaxPages} options={[2, 3, 4, 6, 8].map((n) => ({ value: n }))} />
          </div>
          <button className="btn-primary btn-lg" disabled={!valid || busy}>
            {busy ? <Spinner /> : <Search className="h-4 w-4" aria-hidden />}
            {busy ? "Scanning…" : "Scan for news"}
          </button>
        </div>
      </form>
    </section>
  );
}
