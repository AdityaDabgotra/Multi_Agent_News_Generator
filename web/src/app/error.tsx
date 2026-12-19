"use client";

import { RotateCcw, TriangleAlert } from "lucide-react";

export default function Error({ reset }: { error: Error; reset: () => void }) {
  return (
    <main id="main" className="grid min-h-dvh place-items-center px-4 text-center">
      <div className="glass max-w-md animate-rise rounded-3xl p-10 shadow-lift">
        <span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-rose-500/15 text-rose-600 dark:text-rose-400">
          <TriangleAlert className="h-6 w-6" aria-hidden />
        </span>
        <h1 className="mt-6 font-serif text-3xl font-semibold tracking-tight text-fg">Something went wrong</h1>
        <p className="mt-2 text-muted">Please try again. If it keeps happening, reload the page.</p>
        <button className="btn-primary btn-lg mt-8" onClick={reset}>
          <RotateCcw className="h-4 w-4" aria-hidden /> Try again
        </button>
      </div>
    </main>
  );
}
