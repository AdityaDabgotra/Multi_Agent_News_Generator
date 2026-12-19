"use client";

import clsx from "clsx";
import { AlertTriangle, Check, CheckCircle2, Copy, Info, Loader2, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { titleCase } from "@/lib/format";

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx("animate-spin", className ?? "h-4 w-4")} aria-hidden />;
}

/* ---------- Tones shared by banners, chips and the verdict bar ---------- */

const TONE = {
  good: { chip: "bg-emerald-500/15 text-emerald-800 ring-emerald-500/30 dark:text-emerald-300", bar: "bg-emerald-500" },
  fair: { chip: "bg-emerald-500/10 text-emerald-800 ring-emerald-500/20 dark:text-emerald-300", bar: "bg-emerald-400" },
  warn: { chip: "bg-amber-500/15 text-amber-900 ring-amber-500/30 dark:text-amber-300", bar: "bg-amber-500" },
  weak: { chip: "bg-amber-500/10 text-amber-900 ring-amber-500/20 dark:text-amber-300", bar: "bg-amber-400" },
  bad: { chip: "bg-rose-500/15 text-rose-800 ring-rose-500/30 dark:text-rose-300", bar: "bg-rose-500" },
  info: { chip: "bg-sky-500/15 text-sky-800 ring-sky-500/30 dark:text-sky-300", bar: "bg-sky-500" },
  neutral: { chip: "bg-raised text-muted ring-line", bar: "bg-muted/60" },
} as const;

export function Banner({
  tone = "info",
  children,
  onClose,
}: {
  tone?: "info" | "error" | "success";
  children: ReactNode;
  onClose?: () => void;
}) {
  const styles = {
    info: "border-brand-400/30 bg-brand-500/10 text-fg [&_svg]:text-brand-500",
    error: "border-rose-500/30 bg-rose-500/10 text-fg [&_svg]:text-rose-500",
    success: "border-emerald-500/30 bg-emerald-500/10 text-fg [&_svg]:text-emerald-500",
  }[tone];
  const Icon = tone === "error" ? AlertTriangle : tone === "success" ? CheckCircle2 : Info;
  return (
    <div role={tone === "error" ? "alert" : "status"} className={clsx("flex animate-rise items-start gap-3 rounded-2xl border px-4 py-3.5 text-sm backdrop-blur", styles)}>
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1 break-words leading-relaxed">{children}</div>
      {onClose && (
        <button onClick={onClose} aria-label="Dismiss" className="-m-1.5 grid h-8 w-8 place-items-center rounded-lg text-muted transition hover:bg-fg/10 hover:text-fg">
          <X className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn-soft btn-sm"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1800);
        } catch {
          /* clipboard blocked: nothing to do */
        }
      }}
    >
      {done ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
      <span aria-live="polite">{done ? "Copied" : label}</span>
    </button>
  );
}

export function Modal({
  open,
  onClose,
  title,
  subtitle,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const returnTo = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") return closeRef.current();
      if (e.key !== "Tab" || !panel.current) return;
      // Keep Tab inside the dialog.
      const items = panel.current.querySelectorAll<HTMLElement>('a[href],button:not([disabled]),input,textarea,select,[tabindex]:not([tabindex="-1"])');
      const first = items[0];
      const last = items[items.length - 1];
      if (!first || !last) return;
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      returnTo?.focus?.();
    };
  }, [open]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-6" role="dialog" aria-modal="true" aria-label={title}>
      <button aria-label="Close" tabIndex={-1} className="absolute inset-0 animate-fade bg-canvas/70 backdrop-blur-md" onClick={onClose} />
      <div
        ref={panel}
        tabIndex={-1}
        className="relative flex max-h-[90dvh] w-full max-w-3xl animate-rise flex-col overflow-hidden rounded-t-3xl border border-line bg-surface shadow-lift outline-none sm:rounded-3xl"
      >
        <div className="flex items-start justify-between gap-4 border-b border-line p-5 sm:px-7">
          <div className="min-w-0">
            <h3 className="font-serif text-2xl font-semibold leading-snug tracking-tight text-fg">{title}</h3>
            {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="btn-ghost -mr-2 -mt-1 !px-2.5" aria-label="Close dialog">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="overflow-y-auto p-5 sm:px-7 sm:py-6">{children}</div>
      </div>
    </div>
  );
}

/* ---------- Verdicts and stances ---------- */

const VERDICT_TONE: Record<string, keyof typeof TONE> = {
  strongly_supported: "good",
  supported: "fair",
  partially_supported: "warn",
  insufficient_evidence: "weak",
  unverified: "neutral",
  contradicted: "bad",
  refuted: "bad",
};

export function verdictBar(label: string): string {
  return TONE[VERDICT_TONE[label] ?? "neutral"].bar;
}

export function VerdictBadge({ label }: { label: string }) {
  const tone = TONE[VERDICT_TONE[label] ?? "neutral"];
  return (
    <span className={clsx("chip ring-1 ring-inset", tone.chip)}>
      <span className={clsx("h-1.5 w-1.5 rounded-full", tone.bar)} aria-hidden />
      {titleCase(label)}
    </span>
  );
}

const STANCE_TONE: Record<string, keyof typeof TONE> = { supports: "good", refutes: "bad", context: "info", irrelevant: "neutral" };

export function StanceChip({ stance }: { stance: string }) {
  return <span className={clsx("chip !py-0.5 ring-1 ring-inset", TONE[STANCE_TONE[stance] ?? "neutral"].chip)}>{titleCase(stance)}</span>;
}

/** One bar that shows how the claim verdicts are spread, with the counts spelled out for screen readers. */
export function VerdictBar({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (total === 0) return null;
  const summary = Object.entries(counts).map(([l, n]) => `${n} ${titleCase(l)}`).join(", ");
  return (
    <div role="img" aria-label={`Claim verdicts: ${summary}`} className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full">
      {Object.entries(counts).map(([label, n]) => (
        <span key={label} className={clsx("origin-left animate-grow first:rounded-l-full last:rounded-r-full", verdictBar(label))} style={{ flex: n }} />
      ))}
    </div>
  );
}

export function SectionHeader({
  step,
  title,
  hint,
  right,
}: {
  step?: number;
  title: string;
  hint?: string;
  right?: ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="flex items-center gap-3.5">
        {step !== undefined && (
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 font-serif text-lg font-semibold text-white shadow-[0_8px_20px_-8px_rgb(97_68_240/.8)]">
            {step}
          </span>
        )}
        <div>
          <h2 className="font-serif text-2xl font-semibold leading-tight tracking-tight text-fg">{title}</h2>
          {hint && <p className="mt-0.5 text-sm text-muted">{hint}</p>}
        </div>
      </div>
      {right}
    </div>
  );
}

/** A row of mutually exclusive choices (radio group) styled as a segmented control. */
export function Segmented<T extends string | number>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label?: ReactNode }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-xl bg-raised p-1 ring-1 ring-inset ring-line">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={clsx(
            "min-h-9 min-w-10 rounded-lg px-3.5 text-sm font-semibold transition duration-200",
            value === o.value ? "bg-surface text-brand-700 shadow-sm ring-1 ring-line dark:text-white" : "text-muted hover:text-fg",
          )}
        >
          {o.label ?? o.value}
        </button>
      ))}
    </div>
  );
}
