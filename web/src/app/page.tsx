import { ArrowRight, CirclePlay, Plus, Radio } from "lucide-react";
import { getServerSession } from "next-auth";
import Image from "next/image";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/Logo";
import { Reveal } from "@/components/Reveal";
import { HomeNav, Stories, Walkthrough } from "@/components/Home";
import { authOptions } from "@/lib/auth";
import "./home.css";

const questions = [
  ["Can I choose which sources Meridian uses?", "Yes. Scan a topic, read the articles or their summaries, and deselect any sources you want to leave out before you generate a draft."],
  ["What’s the difference between Quick draft and Deep verify?", "Quick draft writes from your selection and skips independent verification. Deep verify compares claims across sources, groups repeated reporting and shows you where the evidence is weak or conflicting."],
  ["Can I fact-check an article I already have?", "Open Fact-check in your workspace. Paste a public URL or at least 200 characters of article text, then choose up to five claims to investigate."],
  ["Does Meridian publish stories automatically?", "No. Review the draft, check the evidence and decide what to share. You can prepare pitches in the studio and send them yourself."],
];

export default async function Landing() {
  const session = await getServerSession(authOptions);
  if (session?.user) redirect("/studio");

  return (
    <div className="home">
      <HomeNav />
      <main id="main">
        <section className="hero" aria-labelledby="headline">
          <div className="orbital" aria-hidden>
            <Image src="/orbit.webp" alt="" width={1586} height={992} priority unoptimized />
            <svg viewBox="0 0 1586 992" fill="none">
              {[[771,468],[1354,188],[1374,386],[328,685]].map(([x,y],i) =>
                <circle key={x} cx={x} cy={y} r="12" stroke="#91dcff" strokeWidth="2" style={{animationDelay: i * -.85 + "s"}} />
              )}
              <path d="M771 468 C890 170 1200 -5 1354 188 M771 468 Q1090 301 1374 386 M328 685 C385 461 568 344 771 468" stroke="white" strokeWidth="3" />
            </svg>
          </div>
          <div className="wrap relative">
            <p className="kicker"><Radio size={19} aria-hidden /> AI-powered newsroom</p>
            <h1 id="headline">Write the news.<br /><span className="text-gradient">Show the proof.</span></h1>
            <p className="intro">Meridian’s AI agents research your topic, cross-check claims across sources, and draft a cited article for your review.</p>
            <div className="hero-actions">
              <Link className="btn-primary" href="/signup">Start writing <ArrowRight size={19} aria-hidden /></Link>
              <a href="#how" className="btn"><CirclePlay size={19} aria-hidden /> How it works</a>
            </div>
          </div>
        </section>
        <Stories />
        <Reveal className="wrap"><Walkthrough /></Reveal>
        <Reveal className="wrap">
          <section id="faq" className="home-section">
            <div>
              <p className="eyebrow">FAQ</p>
              <h2>Common questions</h2>
            </div>
            <div>
              {questions.map(([q,a]) => (
                <details key={q}>
                  <summary>{q} <Plus size={20} aria-hidden /></summary>
                  <p>{a}</p>
                </details>
              ))}
            </div>
          </section>
        </Reveal>
      </main>
      <footer className="wrap flex flex-wrap items-center justify-between gap-6 border-t border-line py-10">
        <Link href="/" aria-label="Meridian home"><Logo /></Link>
        <div className="flex items-center gap-5">
          <Link href="/login" className="text-sm font-medium">Sign in</Link>
          <Link href="/signup" className="btn-primary">Get started <ArrowRight size={16} aria-hidden /></Link>
        </div>
      </footer>
    </div>
  );
}
