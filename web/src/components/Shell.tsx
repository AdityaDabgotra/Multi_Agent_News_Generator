"use client";

import { FileSearch, LogOut, PanelsTopLeft } from "lucide-react";
import { signOut } from "next-auth/react";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Logo } from "./Logo";
import { ThemeToggle } from "./ThemeToggle";

const NAV = [
  { href: "/studio", label: "News Studio", icon: PanelsTopLeft },
  { href: "/factcheck", label: "Fact-check", icon: FileSearch },
];

export function Shell({user,children}: {
  user: { name?: string | null; email?: string | null; image?: string | null };
  children: ReactNode;
}) {
  const path = usePathname();
  const name = user.name || user.email || "Account";
  return (
    <div className="workspace min-h-dvh">
      <header className="sticky top-0 z-40 border-b border-line bg-canvas/95 backdrop-blur-lg">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-y-3 px-4 py-3 sm:px-8 lg:py-4">
          <Link href="/studio" aria-label="Meridian home"><Logo className="!text-[22px] [&_svg]:w-8"/></Link>
          <nav className="order-last flex w-full gap-1 rounded-xl bg-raised/80 p-1 md:order-none md:w-auto" aria-label="Workspace">
            {NAV.map(({href,label,icon:Icon}) => (
              <Link key={href} href={href} aria-current={path.startsWith(href) ? "page" : undefined}
                className="flex flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium text-muted transition hover:text-fg aria-[current=page]:bg-surface aria-[current=page]:text-accent aria-[current=page]:shadow-soft md:px-5">
                <Icon size={16} aria-hidden />{label}
              </Link>
            ))}
          </nav>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <div className="flex items-center gap-2 border-l border-line pl-3" title={name}>
              {user.image ? <Image src={user.image} alt={name} width={32} height={32} unoptimized className="rounded-full" referrerPolicy="no-referrer" />
                : <span className="grid h-8 w-8 place-items-center rounded-full bg-brand-600 text-sm font-semibold text-white">{name.charAt(0).toUpperCase()}</span>}
              <span className="hidden max-w-32 truncate text-sm lg:block">{name}</span>
            </div>
            <button className="btn-ghost !px-2" aria-label="Sign out" title="Sign out" onClick={() => signOut({ callbackUrl: "/login" })}>
              <LogOut size={17} aria-hidden />
            </button>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-[1360px] px-4 pb-20 pt-6 sm:px-8 lg:pt-12">{children}</main>
    </div>
  );
}
