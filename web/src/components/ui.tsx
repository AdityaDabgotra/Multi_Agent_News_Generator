"use client";

import clsx from "clsx";
import { AlertTriangle, Check, Copy, Info, Loader2, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { titleCase } from "@/lib/format";

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx("animate-spin", className ?? "h-4 w-4")} aria-hidden />;
}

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
    info: "border-brand-200 bg-brand-50 text-brand-900 dark:border-brand-800 dark:bg-brand-900/30 dark:text-brand-100",
    error: "border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100",
    success: "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100",
  }[tone];
  const Icon = tone === "error" ? AlertTriangle : tone === "success" ? Check : Info;
  return (
    <div role={tone === "error" ? "alert" : "status"} className={clsx("flex items-start gap-3 rounded-xl border px-4 py-3 text-sm animate-rise", styles)}>
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1 break-words">{children}</div>
      {onClose && (
        <button onClick={onClose} aria-label="Dismiss" className="rounded p-0.5 opacity-60 hover:opacity-100">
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
      className="btn-soft !px-3 !py-1.5 !text-xs"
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
      {done ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      {done ? "Copied" : label}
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
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-6" role="dialog" aria-modal="true" aria-label={title}>
      <button aria-label="Close" className="absolute inset-0 bg-ink-950/50 backdrop-blur-sm" onClick={onClose} />
      <div className="card relative flex max-h-[88vh] w-full max-w-3xl flex-col animate-rise !shadow-lift">
        <div className="flex items-start justify-between gap-4 border-b border-ink-100 p-5 dark:border-ink-800">
          <div className="min-w-0">
            <h3 className="font-serif text-xl font-semibold leading-snug text-ink-900 dark:text-white">{title}</h3>
            {subtitle && <p className="mt-1 text-sm text-ink-500">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="btn-ghost !p-2" aria-label="Close dialog">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

const VERDICT: Record<string, string> = {
  strongly_supported: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200",
  supported: "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300",
  partially_supported: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200",
  insufficient_evidence: "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300",
  unverified: "bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300",
  contradicted: "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-200",
  refuted: "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-200",
};

export function VerdictBadge({ label }: { label: string }) {
  return <span className={clsx("chip", VERDICT[label] ?? VERDICT.unverified)}>{titleCase(label)}</span>;
}

const STANCE: Record<string, string> = {
  supports: "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300",
  refutes: "bg-rose-50 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300",
  context: "bg-sky-50 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300",
  irrelevant: "bg-ink-100 text-ink-500 dark:bg-ink-800 dark:text-ink-400",
};

export function StanceChip({ stance }: { stance: string }) {
  return <span className={clsx("chip !py-0.5", STANCE[stance] ?? STANCE.irrelevant)}>{titleCase(stance)}</span>;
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
      <div className="flex items-center gap-3">
        {step !== undefined && (
          <span className="grid h-8 w-8 place-items-center rounded-full bg-brand-600 text-sm font-bold text-white shadow-sm">
            {step}
          </span>
        )}
        <div>
          <h2 className="text-lg font-bold tracking-tight text-ink-900 dark:text-white">{title}</h2>
          {hint && <p className="text-sm text-ink-500 dark:text-ink-400">{hint}</p>}
        </div>
      </div>
      {right}
    </div>
  );
}
