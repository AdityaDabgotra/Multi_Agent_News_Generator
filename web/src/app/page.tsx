import { ArrowRight, FileSearch, GitCompare, Layers, Quote, Send, ShieldCheck } from "lucide-react";
import { getServerSession } from "next-auth";
import Link from "next/link";
import { redirect } from "next/navigation";
import { GoogleButton } from "@/components/GoogleButton";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { authOptions } from "@/lib/auth";

const FEATURES = [
  { icon: GitCompare, title: "Cross-checked claims", text: "Every claim is compared with the other sources you pick. Copies of one report never count twice." },
  { icon: Quote, title: "Honest attribution", text: "What only one outlet reports is written as “According to…”, with a clear note that it is unconfirmed." },
  { icon: Layers, title: "Duplicates merged", text: "The same fact from three outlets becomes one claim, with code checks on figures and direction." },
  { icon: ShieldCheck, title: "A visible paper trail", text: "See which source supports, contradicts or only gives context, with the exact words used." },
  { icon: FileSearch, title: "Fact-check any article", text: "Paste a link or text and get a report on its main claims." },
  { icon: Send, title: "Pitch it onward", text: "Draft tailored pitches for news desks and portals in one click." },
];

const STEPS = [
  ["Scan", "Enter a topic. Meridian finds full articles from across the web."],
  ["Select", "Read summaries and choose the sources you trust."],
  ["Generate", "Claims are extracted, cross-checked and written up."],
  ["Publish", "Review the verdicts, then pitch the article to editors."],
];

export default async function Landing() {
  const session = await getServerSession(authOptions);
  if (session?.user) redirect("/studio");
  return (
    <div className="relative overflow-hidden">
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[40rem] bg-gradient-to-b from-brand-100/80 via-ink-50 to-transparent dark:from-brand-900/30 dark:via-ink-950" />
      <header className="mx-auto flex h-20 max-w-6xl items-center justify-between px-4 sm:px-6">
        <Logo />
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <Link href="/login" className="btn-primary">Sign in</Link>
        </div>
      </header>

      <section className="mx-auto max-w-4xl px-4 pb-16 pt-14 text-center sm:px-6 sm:pt-20">
        <span className="chip bg-brand-100 text-brand-700 dark:bg-brand-900/50 dark:text-brand-200">News you can trace back to its sources</span>
        <h1 className="mt-6 text-4xl font-extrabold leading-[1.08] tracking-tight text-ink-900 sm:text-6xl dark:text-white">
          Write the story.<br />
          <span className="bg-gradient-to-r from-brand-600 to-sky-500 bg-clip-text text-transparent">Keep the evidence.</span>
        </h1>
        <p className="mx-auto mt-6 max-w-2xl text-lg text-ink-600 dark:text-ink-300">
          Meridian reads several articles on a topic, cross-checks every claim between independent sources, and writes a
          clear article that says exactly what is confirmed and what is not.
        </p>
        <div className="mx-auto mt-9 flex max-w-sm flex-col items-center gap-3">
          <GoogleButton label="Get started with Google" />
          <Link href="/login" className="flex items-center gap-1 text-sm font-semibold text-brand-600 hover:underline">
            Already have access? Sign in <ArrowRight className="h-4 w-4" />
          </Link>
        </div>

        <div className="card mx-auto mt-16 max-w-2xl animate-float p-5 text-left !shadow-lift" aria-hidden>
          <div className="flex items-center gap-2 text-xs font-semibold text-ink-500">
            <span className="chip bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200">Strongly supported</span>
            3 independent sources
          </div>
          <p className="mt-3 font-serif text-lg text-ink-900 dark:text-white">
            The central bank raised its benchmark rate by 50 basis points to 6% on December 4.
          </p>
          <div className="mt-4 space-y-2 border-t border-ink-100 pt-3 text-sm dark:border-ink-800">
            {["The Hindu", "Forbes India", "IDFC FIRST Bank"].map((s) => (
              <div key={s} className="flex items-center gap-2 text-ink-600 dark:text-ink-300">
                <span className="chip !py-0.5 bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">Supports</span>
                {s}
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <h2 className="text-center text-3xl font-extrabold tracking-tight text-ink-900 dark:text-white">Built to be trusted</h2>
        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <div key={title} className="card p-6 transition hover:-translate-y-0.5 hover:!shadow-lift">
              <span className="grid h-11 w-11 place-items-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-200">
                <Icon className="h-5 w-5" />
              </span>
              <h3 className="mt-4 font-bold text-ink-900 dark:text-white">{title}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-ink-600 dark:text-ink-300">{text}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 pb-24 sm:px-6">
        <div className="card grid gap-8 p-8 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map(([title, text], i) => (
            <div key={title}>
              <span className="grid h-9 w-9 place-items-center rounded-full bg-brand-600 text-sm font-bold text-white">{i + 1}</span>
              <h3 className="mt-3 font-bold text-ink-900 dark:text-white">{title}</h3>
              <p className="mt-1 text-sm text-ink-600 dark:text-ink-300">{text}</p>
            </div>
          ))}
        </div>
      </section>

      <footer className="border-t border-ink-200/70 py-8 text-center text-sm text-ink-500 dark:border-ink-800">
        Meridian · Drafts are for editors to review before anything is published.
      </footer>
    </div>
  );
}
