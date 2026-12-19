import {
  ArrowRight, FileSearch, GitCompare, Layers, ListChecks, Quote, Search, Send, ShieldCheck, Wand2,
} from "lucide-react";
import { getServerSession } from "next-auth";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/Logo";
import { Reveal } from "@/components/Reveal";
import { ThemeToggle } from "@/components/ThemeToggle";
import { authOptions } from "@/lib/auth";

const STEPS = [
  { icon: Search, title: "Scan", text: "Enter a topic. Meridian finds full articles from across the web." },
  { icon: ListChecks, title: "Select", text: "Read summaries and choose the sources you trust." },
  { icon: Wand2, title: "Generate", text: "Claims are extracted, cross-checked and written up." },
  { icon: Send, title: "Publish", text: "Review the verdicts, then pitch the article to editors." },
];

function Window({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={`glass overflow-hidden rounded-3xl shadow-lift ${className}`}>
      <div className="flex items-center gap-2 border-b border-line px-4 py-3">
        <span className="h-2.5 w-2.5 rounded-full bg-rose-400/80" /><span className="h-2.5 w-2.5 rounded-full bg-amber-400/80" /><span className="h-2.5 w-2.5 rounded-full bg-emerald-400/80" />
        <span className="ml-3 text-xs font-medium text-muted">Meridian · News Studio</span>
      </div>
      {children}
    </div>
  );
}

function HeroMock() {
  const rows = [
    { tone: "bg-emerald-500", chip: "bg-emerald-500/15 text-emerald-800 ring-emerald-500/30 dark:text-emerald-300", verdict: "Strongly supported", claim: "The central bank raised its benchmark rate by 50 basis points to 6% on December 4.", sources: ["The Hindu", "Forbes India", "IDFC FIRST Bank"] },
    { tone: "bg-amber-500", chip: "bg-amber-500/15 text-amber-900 ring-amber-500/30 dark:text-amber-300", verdict: "Partially supported", claim: "Home-loan lenders are expected to pass on the full rise.", sources: ["Forbes India"] },
  ];
  return (
    <div className="relative mx-auto mt-16 max-w-5xl animate-rise delay-300" aria-hidden>
      <div className="absolute -inset-x-6 -bottom-10 -top-6 -z-10 rounded-[2.5rem] bg-gradient-to-b from-brand-500/20 via-sky-500/10 to-transparent blur-2xl" />
      <Window>
        <div className="grid gap-0 text-left md:grid-cols-5">
          <div className="p-6 sm:p-8 md:col-span-3">
            <div className="flex flex-wrap gap-2">
              <span className="chip bg-brand-500/15 text-brand-700 ring-1 ring-inset ring-brand-500/30 dark:text-brand-200">News</span>
              <span className="chip bg-raised text-muted ring-1 ring-inset ring-line">2 revisions</span>
              <span className="chip bg-amber-500/15 text-amber-900 ring-1 ring-inset ring-amber-500/30 dark:text-amber-300">Awaiting review</span>
            </div>
            <p className="mt-5 font-serif text-3xl font-semibold leading-tight tracking-tight text-fg sm:text-4xl">Central bank lifts benchmark rate by 50 basis points</p>
            <p className="mt-4 font-serif text-[1.05rem] leading-relaxed text-fg/90">
              The central bank raised its benchmark rate to 6% on December 4, a move reported by three independent outlets.
            </p>
            <p className="mt-3 border-l-4 border-amber-500 pl-4 font-serif text-[1.05rem] leading-relaxed text-fg/90">
              According to one outlet, a further rise is planned for next quarter. This has not been independently confirmed.
            </p>
            <div className="mt-5 space-y-2.5">
              <div className="skeleton h-3 w-11/12" /><div className="skeleton h-3 w-9/12" />
            </div>
          </div>
          <div className="border-t border-line bg-raised/40 p-6 md:col-span-2 md:border-l md:border-t-0">
            <p className="text-sm font-bold text-fg">Claim ledger</p>
            <div className="mt-3 flex h-2.5 gap-0.5 overflow-hidden rounded-full"><span className="flex-[2] bg-emerald-500" /><span className="flex-1 bg-amber-500" /><span className="flex-1 bg-sky-500" /></div>
            <ul className="mt-5 space-y-3">
              {rows.map((r, i) => (
                <li key={r.claim} className="animate-rise rounded-xl border border-line bg-surface/80 p-3.5 [animation-fill-mode:both]" style={{ animationDelay: `${0.7 + i * 0.25}s` }}>
                  <span className={`chip ring-1 ring-inset ${r.chip}`}><span className={`h-1.5 w-1.5 rounded-full ${r.tone}`} />{r.verdict}</span>
                  <p className="mt-2 text-[13px] leading-snug text-fg">{r.claim}</p>
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {r.sources.map((s) => <span key={s} className="chip !py-0.5 bg-emerald-500/10 text-emerald-800 ring-1 ring-inset ring-emerald-500/20 dark:text-emerald-300">✓ {s}</span>)}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </Window>
      <div className="glass absolute -left-3 -top-5 hidden animate-float items-center gap-2 rounded-2xl px-3.5 py-2.5 text-xs font-semibold text-fg shadow-lift sm:flex lg:-left-10">
        <ShieldCheck className="h-4 w-4 text-emerald-500" /> 3 independent sources agree
      </div>
    </div>
  );
}

export default async function Landing() {
  const session = await getServerSession(authOptions);
  if (session?.user) redirect("/studio");

  return (
    <div className="relative">
      <header className="sticky top-0 z-40 border-b border-line/60 bg-canvas/60 backdrop-blur-xl">
        <div className="mx-auto flex h-[4.25rem] max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link href="/" aria-label="Meridian home"><Logo /></Link>
          <nav className="hidden items-center gap-1 md:flex" aria-label="Sections">
            <a href="#features" className="btn-ghost btn-sm !text-sm">Features</a>
            <a href="#how" className="btn-ghost btn-sm !text-sm">How it works</a>
          </nav>
          <div className="flex items-center gap-1.5">
            <ThemeToggle />
            <Link href="/login" className="btn-ghost btn-sm !text-sm">Sign in</Link>
            <Link href="/signup" className="btn-primary btn-sm !text-sm">Get started</Link>
          </div>
        </div>
      </header>

      <main id="main">
        <section className="relative overflow-hidden px-4 pb-24 pt-16 text-center sm:px-6 sm:pt-24">
          <div aria-hidden className="grid-fade pointer-events-none absolute inset-x-0 top-0 -z-10 h-[46rem]" />
          <p className="eyebrow animate-rise">
            <span className="relative flex h-2 w-2"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand-400 opacity-75" /><span className="relative inline-flex h-2 w-2 rounded-full bg-brand-500" /></span>
            News you can trace back to its sources
          </p>
          <h1 className="mx-auto mt-7 max-w-4xl animate-rise font-serif text-5xl font-semibold leading-[1.02] tracking-tight text-fg delay-100 sm:text-7xl">
            Write the story.<br /><span className="text-gradient italic">Keep the evidence.</span>
          </h1>
          <p className="mx-auto mt-7 max-w-2xl animate-rise text-lg leading-relaxed text-muted delay-200 sm:text-xl">
            Meridian reads several articles on a topic, cross-checks every claim between independent sources, and writes a clear
            article that says exactly what is confirmed and what is not.
          </p>
          <div className="mt-10 flex animate-rise flex-col items-center justify-center gap-3 delay-300 sm:flex-row">
            <Link href="/signup" className="btn-primary btn-lg w-full shadow-glow sm:w-auto">Get started <ArrowRight className="h-4 w-4" aria-hidden /></Link>
            <Link href="/login" className="btn-outline btn-lg w-full sm:w-auto">Sign in</Link>
          </div>
          <p className="mt-4 text-sm text-muted">Sign up with Google, or with an email and password.</p>
          <HeroMock />
        </section>

        <section className="border-y border-line/60 bg-surface/40 backdrop-blur-sm">
          <ul className="mx-auto grid max-w-6xl gap-px px-4 py-6 text-sm font-medium text-muted sm:grid-cols-3 sm:px-6">
            {[
              [GitCompare, "Cross-checked between independent sources"],
              [Quote, "Every sentence traceable to its source"],
              [ShieldCheck, "Nothing is sent without your review"],
            ].map(([Icon, text]) => {
              const I = Icon as typeof GitCompare;
              return <li key={text as string} className="flex items-center justify-center gap-2.5 py-2"><I className="h-4 w-4 text-brand-500" aria-hidden />{text as string}</li>;
            })}
          </ul>
        </section>

        <section id="features" className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 sm:px-6">
          <Reveal className="mx-auto max-w-2xl text-center">
            <p className="text-sm font-semibold uppercase tracking-wider text-brand-600 dark:text-brand-300">Why Meridian</p>
            <h2 className="mt-3 font-serif text-4xl font-semibold tracking-tight text-fg sm:text-5xl">Built to be trusted</h2>
            <p className="mt-4 text-lg text-muted">Speed without guesswork: each claim keeps a visible trail back to the words that back it up.</p>
          </Reveal>

          <div className="mt-14 grid gap-5 lg:grid-cols-6">
            <Reveal className="lg:col-span-4">
              <div className="card card-hover h-full overflow-hidden p-7 sm:p-8">
                <span className="grid h-11 w-11 place-items-center rounded-xl bg-brand-500/15 text-brand-600 dark:text-brand-300"><GitCompare className="h-5 w-5" /></span>
                <h3 className="mt-5 font-serif text-2xl font-semibold text-fg">Cross-checked claims</h3>
                <p className="mt-2 max-w-md leading-relaxed text-muted">Every claim is compared with the other sources you pick. Copies of one report never count twice.</p>
                <div className="mt-6 space-y-2 rounded-2xl border border-line bg-raised/50 p-4" aria-hidden>
                  {["The Hindu", "Forbes India", "IDFC FIRST Bank"].map((s) => (
                    <div key={s} className="flex items-center justify-between gap-3 rounded-xl bg-surface px-3.5 py-2.5 text-sm">
                      <span className="font-medium text-fg">{s}</span>
                      <span className="chip bg-emerald-500/15 text-emerald-800 ring-1 ring-inset ring-emerald-500/30 dark:text-emerald-300">Supports</span>
                    </div>
                  ))}
                </div>
              </div>
            </Reveal>
            <Reveal className="lg:col-span-2" delay={80}>
              <div className="card card-hover h-full p-7">
                <span className="grid h-11 w-11 place-items-center rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300"><Quote className="h-5 w-5" /></span>
                <h3 className="mt-5 font-serif text-2xl font-semibold text-fg">Honest attribution</h3>
                <p className="mt-2 leading-relaxed text-muted">What only one outlet reports is written as “According to…”, with a clear note that it is unconfirmed.</p>
                <p className="mt-5 border-l-4 border-amber-500 pl-3 font-serif text-[15px] italic leading-snug text-fg/90" aria-hidden>According to one outlet, a further rise is planned.</p>
              </div>
            </Reveal>
            {[
              { icon: Layers, title: "Duplicates merged", text: "The same fact from three outlets becomes one claim, with code checks on figures and direction." },
              { icon: ShieldCheck, title: "A visible paper trail", text: "See which source supports, contradicts or only gives context, with the exact words used." },
              { icon: FileSearch, title: "Fact-check any article", text: "Paste a link or text and get a report on its main claims." },
            ].map(({ icon: Icon, title, text }, i) => (
              <Reveal key={title} className="lg:col-span-2" delay={i * 80}>
                <div className="card card-hover h-full p-7">
                  <span className="grid h-11 w-11 place-items-center rounded-xl bg-brand-500/15 text-brand-600 dark:text-brand-300"><Icon className="h-5 w-5" /></span>
                  <h3 className="mt-5 font-serif text-2xl font-semibold text-fg">{title}</h3>
                  <p className="mt-2 leading-relaxed text-muted">{text}</p>
                </div>
              </Reveal>
            ))}
            <Reveal className="lg:col-span-6">
              <div className="card card-hover flex flex-col items-start gap-6 p-7 sm:flex-row sm:items-center sm:justify-between sm:p-8">
                <div className="flex items-start gap-4">
                  <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-sky-500/15 text-sky-700 dark:text-sky-300"><Send className="h-5 w-5" /></span>
                  <div>
                    <h3 className="font-serif text-2xl font-semibold text-fg">Pitch it onward</h3>
                    <p className="mt-1.5 max-w-xl leading-relaxed text-muted">Draft tailored pitches for news desks and portals in one click. Nothing is sent automatically.</p>
                  </div>
                </div>
                <Link href="/signup" className="btn-outline shrink-0">Try it <ArrowRight className="h-4 w-4" aria-hidden /></Link>
              </div>
            </Reveal>
          </div>
        </section>

        <section id="how" className="mx-auto max-w-6xl scroll-mt-20 px-4 pb-24 sm:px-6">
          <Reveal className="mx-auto max-w-2xl text-center">
            <p className="text-sm font-semibold uppercase tracking-wider text-brand-600 dark:text-brand-300">How it works</p>
            <h2 className="mt-3 font-serif text-4xl font-semibold tracking-tight text-fg sm:text-5xl">From topic to cited article</h2>
          </Reveal>
          <ol className="relative mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            <div aria-hidden className="absolute left-[12%] right-[12%] top-[2.9rem] hidden h-px bg-gradient-to-r from-transparent via-brand-400/60 to-transparent lg:block" />
            {STEPS.map(({ icon: Icon, title, text }, i) => (
              <Reveal key={title} delay={i * 90}>
                <li className="glass relative h-full rounded-2xl p-6">
                  <span className="relative grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-br from-brand-500 to-brand-700 text-white shadow-[0_10px_24px_-10px_rgb(97_68_240/.9)]"><Icon className="h-5 w-5" /></span>
                  <p className="mt-5 text-xs font-bold uppercase tracking-wider text-muted">Step {i + 1}</p>
                  <h3 className="mt-1 font-serif text-2xl font-semibold text-fg">{title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-muted">{text}</p>
                </li>
              </Reveal>
            ))}
          </ol>
        </section>

        <section className="mx-auto max-w-6xl px-4 pb-24 sm:px-6">
          <Reveal>
            <div className="noise relative overflow-hidden rounded-[2rem] bg-gradient-to-br from-brand-800 via-brand-700 to-brand-600 px-6 py-16 text-center shadow-lift sm:px-12">
              <div aria-hidden className="absolute -right-20 -top-24 h-72 w-72 rounded-full bg-sky-400/30 blur-3xl" />
              <div aria-hidden className="absolute -bottom-24 -left-16 h-72 w-72 rounded-full bg-amber-400/20 blur-3xl" />
              <h2 className="relative mx-auto max-w-2xl font-serif text-4xl font-semibold leading-tight tracking-tight text-white sm:text-5xl">Your next story, with receipts.</h2>
              <p className="relative mx-auto mt-4 max-w-xl text-lg text-white/80">Create an account and cross-check your first topic in minutes.</p>
              <div className="relative mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row">
                <Link href="/signup" className="btn btn-lg w-full bg-white text-brand-800 shadow-lg hover:bg-brand-50 sm:w-auto">Create your account <ArrowRight className="h-4 w-4" aria-hidden /></Link>
                <Link href="/login" className="btn btn-lg w-full border border-white/30 text-white hover:bg-white/10 sm:w-auto">Sign in</Link>
              </div>
            </div>
          </Reveal>
        </section>
      </main>

      <footer className="border-t border-line/70 py-10">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-4 text-sm text-muted sm:flex-row sm:px-6">
          <Logo className="opacity-80 [&_span:last-child]:text-base" />
          <p>Drafts are for editors to review before anything is published.</p>
        </div>
      </footer>
    </div>
  );
}
