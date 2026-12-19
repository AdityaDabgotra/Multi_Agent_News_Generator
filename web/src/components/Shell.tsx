"use client";

import clsx from "clsx";
import { FileSearch, LogOut, Newspaper } from "lucide-react";
import { signOut } from "next-auth/react";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Logo } from "./Logo";
import { ThemeToggle } from "./ThemeToggle";

const NAV = [
  { href: "/studio", label: "News Studio", icon: Newspaper },
  { href: "/factcheck", label: "Fact-check", icon: FileSearch },
];

export function Shell({
  user,
  children,
}: {
  user: { name?: string | null; email?: string | null; image?: string | null };
  children: ReactNode;
}) {
  const path = usePathname();
  const initial = (user.name ?? user.email ?? "?").slice(0, 1).toUpperCase();
  return (
    <div className="min-h-dvh">
      <header className="sticky top-0 z-40 border-b border-line/70 bg-canvas/70 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:gap-6 sm:px-6">
          <Link href="/studio" aria-label="Meridian home" className="shrink-0">
            <Logo />
          </Link>
          <nav className="flex items-center gap-1 rounded-2xl bg-raised/70 p-1 ring-1 ring-inset ring-line" aria-label="Main">
            {NAV.map(({ href, label, icon: Icon }) => {
              const active = path.startsWith(href);
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={clsx(
                    "flex min-h-9 items-center gap-2 rounded-xl px-3 text-sm font-semibold transition duration-200",
                    active ? "bg-surface text-fg shadow-sm ring-1 ring-line" : "text-muted hover:text-fg",
                  )}
                >
                  <Icon className={clsx("h-4 w-4", active && "text-brand-500")} aria-hidden />
                  <span className="hidden sm:inline">{label}</span>
                </Link>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-1.5">
            <ThemeToggle />
            <div className="flex items-center gap-2.5 rounded-full border border-line bg-surface/70 py-1 pl-1 pr-1 md:pr-3.5">
              {user.image ? (
                <Image src={user.image} alt="" width={32} height={32} unoptimized className="h-8 w-8 rounded-full" referrerPolicy="no-referrer" />
              ) : (
                <span className="grid h-8 w-8 place-items-center rounded-full bg-gradient-to-br from-brand-500 to-brand-700 text-sm font-bold text-white">{initial}</span>
              )}
              <span className="hidden max-w-[10rem] truncate text-sm font-medium text-fg md:block">{user.name ?? user.email}</span>
            </div>
            <button className="btn-ghost !px-2.5" aria-label="Sign out" title="Sign out" onClick={() => signOut({ callbackUrl: "/login" })}>
              <LogOut className="h-[18px] w-[18px]" aria-hidden />
            </button>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-6xl px-4 py-10 sm:px-6">{children}</main>
    </div>
  );
}
