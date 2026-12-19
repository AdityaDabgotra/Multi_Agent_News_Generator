import { Check, ShieldCheck } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "../Logo";
import { ThemeToggle } from "../ThemeToggle";

const EXAMPLE = [
  { claim: "The central bank raised its benchmark rate by 50 basis points.", verdict: "Strongly supported", note: "3 independent sources", tone: "bg-emerald-500" },
  { claim: "Lenders are expected to pass the rise on to borrowers.", verdict: "Partially supported", note: "2 sources, one hedged", tone: "bg-amber-500" },
  { claim: "A further rise is planned for next quarter.", verdict: "Single source", note: "Written as “According to…”", tone: "bg-sky-500" },
];

function BrandPanel() {
  return (
    <aside className="noise relative hidden flex-col justify-between overflow-hidden border-r border-line/70 bg-surface/40 p-12 backdrop-blur-sm lg:flex">
      <Link href="/" aria-label="Meridian home" className="w-fit">
        <Logo />
      </Link>

      <div className="max-w-xl">
        <p className="eyebrow">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand-400 opacity-75" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-brand-500" />
          </span>
          News you can trace back to its sources
        </p>
        <h2 className="mt-6 font-serif text-5xl font-semibold leading-[1.05] tracking-tight text-fg xl:text-6xl">
          Every claim,<br />
          <span className="text-gradient italic">traced to its source.</span>
        </h2>

        <div className="glass mt-10 rounded-2xl p-2 shadow-lift" aria-label="Example claim ledger">
          <p className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wider text-muted">Example claim ledger</p>
          <ul>
            {EXAMPLE.map((row, i) => (
              <li
                key={row.claim}
                className="animate-rise rounded-xl px-3 py-3 [animation-fill-mode:both]"
                style={{ animationDelay: `${0.25 + i * 0.18}s` }}
              >
                <div className="flex items-center gap-2 text-xs font-semibold text-fg">
                  <span className={`h-2 w-2 rounded-full ${row.tone}`} aria-hidden />
                  {row.verdict}
                  <span className="font-normal text-muted">· {row.note}</span>
                </div>
                <p className="mt-1.5 font-serif text-[1.05rem] leading-snug text-fg">{row.claim}</p>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted">
        {["Cross-checked between sources", "Every sentence cited", "Human review before publishing"].map((t) => (
          <li key={t} className="flex items-center gap-2">
            <Check className="h-4 w-4 text-emerald-500" aria-hidden /> {t}
          </li>
        ))}
      </ul>
    </aside>
  );
}

export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle: string; children: ReactNode; footer: ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.08fr_1fr]">
      <BrandPanel />
      <main id="main" className="relative flex flex-col px-5 py-5 sm:px-10">
        <div className="flex items-center justify-between lg:justify-end">
          <Link href="/" aria-label="Meridian home" className="lg:hidden">
            <Logo />
          </Link>
          <ThemeToggle />
        </div>

        <div className="mx-auto flex w-full max-w-[26rem] flex-1 flex-col justify-center py-8">
          <div className="animate-rise">
            <h1 className="font-serif text-4xl font-semibold tracking-tight text-fg">{title}</h1>
            <p className="mt-2 text-[0.95rem] leading-relaxed text-muted">{subtitle}</p>
            <div className="mt-8">{children}</div>
            <div className="mt-7 text-center text-sm text-muted">{footer}</div>
          </div>
          <p className="mt-8 flex items-start justify-center gap-2 text-center text-xs leading-relaxed text-muted">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" aria-hidden />
            Passwords are hashed with bcrypt before they are stored. Google sign-in never shares your password.
          </p>
        </div>
      </main>
    </div>
  );
}
