"use client";

import Image from "next/image";
import { ArrowRight, Radio, Search } from "lucide-react";
import { stories } from "@/lib/stories";
import { Segmented, Spinner } from "../ui";

export function TopicForm({topic,setTopic,maxPages,setMaxPages,busy,onScan}: {
  topic:string; setTopic:(v:string)=>void; maxPages:number; setMaxPages:(n:number)=>void;
  busy:boolean; onScan:()=>void;
}) {
  const valid = topic.trim().length >= 3;
  return (
    <section id="scan">
      <div className="card overflow-hidden">
        <header className="relative isolate overflow-hidden bg-[#070c18] px-6 py-10 text-white sm:p-10">
          <Image src="/orbit.webp" alt="" width={1586} height={992} unoptimized priority
            className="absolute -right-6 top-0 -z-10 w-2/3 opacity-60 mix-blend-screen sm:opacity-100 [mask-image:linear-gradient(90deg,transparent,black)]" />
          <p className="eyebrow !text-blue-300"><Radio size={16}/> Topic scan</p>
          <h2 className="mt-4 max-w-[18ch] text-4xl font-semibold leading-[1.07] tracking-[-.055em] sm:text-5xl">What are you<br />covering?</h2>
        </header>
        <form className="space-y-6 p-5 sm:p-9" onSubmit={e => {e.preventDefault(); if (valid && !busy) onScan();}}>
          <div>
            <label htmlFor="topic" className="label">Story topic</label>
            <div className="relative">
              <Search size={19} className="absolute left-4 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
              <input id="topic" className="input !min-h-14 !pl-12 sm:!text-lg" value={topic} maxLength={200}
                placeholder="Search a topic or event" onChange={e => setTopic(e.target.value)} />
            </div>
            <p className="mt-2 text-xs text-muted">{topic && !valid ? "Enter at least three characters." : "Use a few keywords to find relevant articles."}</p>
          </div>
          <div className="flex flex-wrap items-end justify-between gap-5">
            <div>
              <span className="label">Article limit</span>
              <Segmented label="Article limit" value={maxPages} onChange={setMaxPages} options={[2,3,4,6,8].map(value => ({ value }))} />
            </div>
            <button className="btn-primary btn-lg w-full sm:w-auto" disabled={!valid || busy}>
              {busy ? <><Spinner /> Working…</> : <>Scan for news <ArrowRight size={17}/></>}
            </button>
          </div>
        </form>
      </div>
      <div className="mb-4 mt-9 flex items-center gap-4"><h3 className="text-lg font-semibold">Try a topic</h3><div className="h-px flex-1 bg-line" /></div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {stories.map(({image,topic:idea}) => (
          <button key={image} className="group card card-hover overflow-hidden text-left" onClick={() => {
            setTopic(idea); document.getElementById("topic")?.focus();
          }}>
            <div className="relative aspect-[2] overflow-hidden">
              <Image src={"/"+image+".webp"} fill unoptimized alt="" className="object-cover transition duration-500 group-hover:scale-110" />
            </div>
            <span className="block p-3 text-[13px] font-medium">{idea}</span>
          </button>
        ))}
      </div>
    </section>
  );
}
