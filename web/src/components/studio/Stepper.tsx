import clsx from "clsx";
import { Check } from "lucide-react";

export type StepStatus = "done" | "current" | "todo";

export function Stepper({ steps }: { steps: { id: string; label: string; status: StepStatus }[] }) {
  return (
    <ol className="glass sticky top-[4.5rem] z-30 flex items-center gap-1 overflow-x-auto rounded-2xl p-1.5" aria-label="Progress">
      {steps.map((s, i) => (
        <li key={s.id} className="flex min-w-0 flex-1 items-center">
          <a
            href={`#${s.id}`}
            aria-current={s.status === "current" ? "step" : undefined}
            className={clsx(
              "flex min-h-10 min-w-0 flex-1 items-center justify-center gap-2.5 rounded-xl px-3 text-sm font-semibold transition duration-200 sm:justify-start",
              s.status === "current" && "bg-brand-500/15 text-fg ring-1 ring-inset ring-brand-400/40",
              s.status === "done" && "text-fg hover:bg-raised",
              s.status === "todo" && "text-muted hover:bg-raised hover:text-fg",
            )}
          >
            <span
              className={clsx(
                "grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-bold transition",
                s.status === "done" && "bg-emerald-500 text-white",
                s.status === "current" && "bg-brand-600 text-white shadow-[0_0_0_4px_rgb(116_97_251/.22)]",
                s.status === "todo" && "bg-raised text-muted ring-1 ring-inset ring-line",
              )}
            >
              {s.status === "done" ? <Check className="h-3.5 w-3.5" aria-hidden /> : i + 1}
            </span>
            <span className="hidden truncate sm:inline">{s.label}</span>
            <span className="sr-only sm:hidden">{s.label}</span>
          </a>
        </li>
      ))}
    </ol>
  );
}
