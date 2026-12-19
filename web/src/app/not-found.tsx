import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { Logo } from "@/components/Logo";

export default function NotFound() {
  return (
    <main id="main" className="grid min-h-dvh place-items-center px-4 text-center">
      <div className="animate-rise">
        <Link href="/" aria-label="Meridian home" className="mx-auto flex w-fit"><Logo /></Link>
        <p className="mt-14 font-serif text-[8rem] font-semibold italic leading-none tracking-tight text-gradient sm:text-[11rem]">404</p>
        <h1 className="mt-2 font-serif text-3xl font-semibold tracking-tight text-fg">This page is not in our records</h1>
        <p className="mx-auto mt-3 max-w-sm text-muted">We could not trace that address back to a source. It may have moved or never existed.</p>
        <Link href="/" className="btn-primary btn-lg mt-9"><ArrowLeft className="h-4 w-4" aria-hidden /> Back to Meridian</Link>
      </div>
    </main>
  );
}
