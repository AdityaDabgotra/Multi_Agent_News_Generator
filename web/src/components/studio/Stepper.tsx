import clsx from "clsx";
import { Check } from "lucide-react";

export type StepStatus = "done" | "current" | "todo";

export function Stepper({ steps }: { steps: { id: string; label: string; status: StepStatus }[] }) {
  return (
    <ol className="card flex items-center gap-1 overflow-x-auto p-2" aria-label="Progress">
      {steps.map((s, i) => (
        <li key={s.id} className="flex min-w-0 flex-1 items-center">
          <a
            href={`#${s.id}`}
            className={clsx(
              "flex min-w-0 flex-1 items-center gap-2.5 rounded-xl px-3 py-2 text-sm font-semibold transition",
              s.status === "current" && "bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-200",
              s.status === "done" && "text-ink-700 hover:bg-ink-50 dark:text-ink-200 dark:hover:bg-ink-800",
              s.status === "todo" && "text-ink-400 hover:bg-ink-50 dark:hover:bg-ink-800",
            )}
          >
            <span
              className={clsx(
                "grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-bold",
                s.status === "done" && "bg-emerald-500 text-white",
                s.status === "current" && "bg-brand-600 text-white",
                s.status === "todo" && "bg-ink-100 text-ink-500 dark:bg-ink-800",
              )}
            >
              {s.status === "done" ? <Check className="h-3.5 w-3.5" /> : i + 1}
            </span>
            <span className="truncate">{s.label}</span>
          </a>
        </li>
      ))}
    </ol>
  );
}
