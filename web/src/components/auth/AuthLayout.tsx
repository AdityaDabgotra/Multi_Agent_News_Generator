import { ArrowLeft, Radio } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "../Logo";
import { ThemeToggle } from "../ThemeToggle";

export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle: string; children: ReactNode; footer: ReactNode }) {
  return (
    <div className="grid min-h-dvh bg-surface lg:grid-cols-2">
      <aside className="relative isolate hidden overflow-hidden bg-[#060910] p-[5vw] text-white lg:block">
        <Image src="/orbit.webp" alt="" unoptimized width={1586} height={992} priority
          className="absolute bottom-0 right-0 -z-10 h-[53%] w-full object-cover object-right-top mix-blend-screen [mask-image:linear-gradient(transparent,black_22%)]" />
        <Link href="/" aria-label="Meridian home"><Logo /></Link>
        <div className="mt-[9vh] animate-rise">
          <p className="eyebrow !text-blue-300"><Radio size={17}/> AI-powered newsroom</p>
          <h2 className="mt-5 text-[min(4.65vw,7vh)] font-semibold leading-[1.04] tracking-[-.06em]">
            Write the news.<br /><span className="text-gradient">Show the proof.</span>
          </h2>
        </div>
      </aside>
      <main id="main" className="flex flex-col px-6 py-6 sm:px-10">
        <div className="flex items-center justify-between">
          <Link href="/" aria-label="Meridian home" className="lg:hidden"><Logo /></Link>
          <Link className="hidden items-center gap-2 text-sm text-muted hover:text-accent lg:flex" href="/"><ArrowLeft size={16} />Overview</Link>
          <ThemeToggle />
        </div>
        <div className="mx-auto flex w-full max-w-[25rem] flex-1 animate-rise flex-col justify-center py-8">
          <h1 className="text-[2rem] font-semibold leading-tight tracking-[-.05em] sm:text-4xl">{title}</h1>
          <p className="mt-3 text-[15px] leading-relaxed text-muted">{subtitle}</p>
          <div className="mt-7 [&_.input]:min-h-12 [&_button.btn-outline]:min-h-12">{children}</div>
          <div className="mt-7 text-center text-sm text-muted">{footer}</div>
        </div>
      </main>
    </div>
  );
}
