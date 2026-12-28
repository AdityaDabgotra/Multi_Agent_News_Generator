"use client";

import { ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, Check, ChevronRight, Files, Menu, Search, ShieldCheck, X } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { stories } from "@/lib/stories";
import { Logo } from "./Logo";
import { ThemeToggle } from "./ThemeToggle";
import { Modal, VerdictBadge } from "./ui";

const nav = [["main","Overview"],["samples","Sample stories"],["how","How it works"],["faq","FAQ"]] as const;

export function HomeNav() {
  const [menu, setMenu] = useState(false);
  const [active, setActive] = useState("main");
  useEffect(() => {
    function update() {
      const current = nav.filter(([id]) => (document.getElementById(id)?.getBoundingClientRect().top ?? Infinity) < 140);
      const bottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      setActive(bottom ? "faq" : current.at(-1)?.[0] ?? "main");
    }
    update();
    window.addEventListener("scroll",update,{passive:true});
    return () => window.removeEventListener("scroll",update);
  },[]);
  return (
    <header className="home-nav" onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setMenu(false); }} onKeyDown={e => e.key === "Escape" && setMenu(false)}>
      <div className="wrap">
        <Link href="/" aria-label="Meridian home" onClick={() => setMenu(false)}><Logo /></Link>
        <nav id="navigation" aria-label="Sections" className={menu ? "expanded" : ""}>
          {nav.map(([id,label]) => (
            <a key={id} href={"#" + id} aria-current={active === id ? "location" : undefined} onClick={() => setMenu(false)}>{label}</a>
          ))}
        </nav>
        <div className="flex items-center gap-2 sm:gap-5">
          <ThemeToggle />
          <Link className="signin" href="/login">Sign in</Link>
          <Link className="btn join" href="/signup">Get started <ArrowUpRight size={16} aria-hidden /></Link>
          <button aria-label={menu ? "Close navigation" : "Open navigation"} aria-expanded={menu} aria-controls="navigation"
            className="menu-trigger" onClick={() => setMenu(!menu)}>{menu ? <X /> : <Menu />}</button>
        </div>
      </div>
    </header>
  );
}

type Story = typeof stories[number];

export function Stories() {
  const rail = useRef<HTMLDivElement>(null);
  const [story, setStory] = useState<Story>();
  const [evidence, setEvidence] = useState(false);
  function slide(direction: number) {
    const el = rail.current;
    if (!el || !el.children[1]) return;
    const max = el.scrollWidth - el.clientWidth;
    const step = (el.children[1] as HTMLElement).offsetLeft;
    const wrap = direction > 0 ? el.scrollLeft >= max - 2 : el.scrollLeft < 2;
    el.scrollTo({left: wrap ? (direction > 0 ? 0 : max) : el.scrollLeft + step * direction});
  }

  return (
    <section className="wrap stories" id="samples" aria-label="Sample stories">
      <div className="mb-5 flex items-center justify-between">
        <h2 className="flex items-center gap-3 text-[22px] font-semibold"><BookOpen size={22} className="text-accent" aria-hidden />Sample stories</h2>
        <div className="flex gap-2">
          <button className="round" aria-label="Previous story" onClick={() => slide(-1)}><ArrowLeft size={18}/></button>
          <button className="round" aria-label="Next story" onClick={() => slide(1)}><ArrowRight size={18}/></button>
        </div>
      </div>
      <div className="rail" ref={rail}>
        {stories.map(item => (
          <button key={item.image} className="story" aria-haspopup="dialog" onClick={() => { setStory(item); setEvidence(false); }}>
            <Image src={"/"+item.image+".webp"} alt="" fill unoptimized />
            <span className="story-top"><span>{item.category}</span><ArrowUpRight size={20} aria-hidden /></span>
            <span className="story-title">{item.title}</span>
          </button>
        ))}
      </div>
      {story && (
        <Modal open onClose={() => setStory(undefined)} title={story.title} subtitle={"Fictional sample · " + story.category}>
          <div className="mb-5 flex gap-2">
            <button className={evidence ? "btn-ghost" : "btn-soft"} aria-pressed={!evidence} onClick={() => setEvidence(false)}>Article</button>
            <button className={evidence ? "btn-soft" : "btn-ghost"} aria-pressed={evidence} onClick={() => setEvidence(true)}>Evidence ({story.sources.length})</button>
          </div>
          {evidence ? (
            <div className="animate-rise space-y-4">
              {story.sources.map(([name,excerpt],i) => (
                <div key={name} className="rounded-xl border border-line p-4">
                  <h4 className="mb-2 font-semibold"><span className="mr-2 text-accent">[{i+1}]</span>{name}</h4>
                  <blockquote className="text-sm leading-6 text-muted">“{excerpt}”</blockquote>
                </div>
              ))}
            </div>
          ) : (
            <div className="animate-rise">
              <Image src={"/"+story.image+".webp"} alt="" width={900} height={507} unoptimized className="mb-5 h-44 w-full rounded-xl object-cover" />
              <VerdictBadge label="supported" />
              <p className="mb-4 mt-2 font-serif text-xl">{story.lead} <button className="font-sans text-sm text-accent" onClick={() => setEvidence(true)}>[1, 2]</button></p>
              <VerdictBadge label="unverified" />
              <p className="mt-2 font-serif text-xl">{story.caveat}</p>
            </div>
          )}
          <Link className="btn-primary mt-6" href="/signup">Start writing <ArrowRight size={16} /></Link>
        </Modal>
      )}
    </section>
  );
}

const steps = [
  {title:"Research a topic", text:"Enter a topic and choose how many articles to scan. Read the sources, compare summaries and select what belongs in your draft.", icon:Search},
  {title:"Compare claims", text:"Use Deep verify to compare independent accounts. Meridian groups syndicated copies and flags claims that need a closer look.", icon:ShieldCheck},
  {title:"Review your draft", text:"Follow citations back to source passages, check the wording and prepare pitches for the editors you choose.", icon:Files},
];

export function Walkthrough() {
  const [step, setStep] = useState(0);
  const sample = stories[1]!;
  return (
    <section id="how" className="home-section">
      <div>
        <p className="eyebrow">How it works</p>
        <h2>From topic to story</h2>
        {steps.map(({title,text,icon:Icon},i) => (
          <button key={title} className="tour-step" aria-pressed={i === step} onClick={() => setStep(i)}>
            <Icon size={20} aria-hidden />
            <span>{title}{step === i && <small>{text}</small>}</span>
            <ChevronRight size={18} className="ml-auto" aria-hidden />
          </button>
        ))}
      </div>
      <div className="preview">
        <div className="mb-6 flex justify-between font-mono text-xs uppercase tracking-widest text-muted"><span>Studio preview</span> 0{step+1} / 03</div>
        <div key={step} className="animate-rise">
          {step === 0 ? <>
            <div className="mb-6 flex items-center gap-3 rounded-xl border border-line bg-canvas p-4"><Search size={18} />{sample.topic}</div>
            {sample.sources.map(([name]) => <div className="flex items-center gap-3 border-t border-line py-4 text-sm" key={name}><Check className="text-accent" size={18} />{name}</div>)}
          </> : step === 1 ? <>
            <VerdictBadge label="supported" /><p className="mb-6 mt-2">{sample.lead}</p>
            <VerdictBadge label="unverified" /><p className="mt-2">{sample.caveat}</p>
          </> : <>
            <h3 className="mb-4 font-serif text-3xl">{sample.title}</h3>
            <p className="font-serif text-xl leading-relaxed">{sample.lead} <sup className="font-sans text-accent">[1, 2]</sup></p>
          </>}
        </div>
        <button className="btn-ghost mt-auto self-end" onClick={() => setStep((step+1)%3)}>{step === 2 ? "Start over" : "Next step"} <ArrowRight size={16}/></button>
      </div>
    </section>
  );
}
