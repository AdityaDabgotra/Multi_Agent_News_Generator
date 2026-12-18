import { ShieldCheck } from "lucide-react";
import type { Metadata } from "next";
import { getServerSession } from "next-auth";
import Link from "next/link";
import { redirect } from "next/navigation";
import { GoogleButton } from "@/components/GoogleButton";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { authOptions } from "@/lib/auth";

export const metadata: Metadata = { title: "Sign in" };

const MESSAGES: Record<string, string> = {
  AccessDenied: "That Google account is not on the allowed list. Try another account or ask the owner for access.",
  OAuthSignin: "Google could not start the sign-in. Check the client ID and secret.",
  OAuthCallback: "Google sent back something unexpected. Check the redirect URI in Google Cloud.",
  OAuthAccountNotLinked: "That email is already linked to a different sign-in method.",
  Configuration: "Sign-in is not set up correctly on the server (see NEXTAUTH_SECRET and the Google keys).",
  SessionRequired: "Please sign in to continue.",
};

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const session = await getServerSession(authOptions);
  if (session?.user) redirect("/studio");
  const { error } = await searchParams;
  const message = error ? (MESSAGES[error] ?? "Sign-in failed. Please try again.") : null;

  return (
    <div className="relative grid min-h-screen place-items-center overflow-hidden px-4">
      <div aria-hidden className="pointer-events-none absolute inset-0 -z-10">
        <div className="absolute -left-24 -top-24 h-96 w-96 rounded-full bg-brand-300/40 blur-3xl dark:bg-brand-700/30" />
        <div className="absolute -bottom-32 -right-24 h-[28rem] w-[28rem] rounded-full bg-sky-300/40 blur-3xl dark:bg-sky-700/20" />
      </div>
      <div className="absolute right-4 top-4">
        <ThemeToggle />
      </div>
      <div className="w-full max-w-md animate-rise">
        <Link href="/" className="mb-8 flex justify-center">
          <Logo />
        </Link>
        <div className="card p-8 !shadow-lift">
          <h1 className="text-2xl font-extrabold tracking-tight text-ink-900 dark:text-white">Welcome back</h1>
          <p className="mt-2 text-sm text-ink-500 dark:text-ink-400">
            Sign in with Google to open your studio. Your articles and checks stay private to your account.
          </p>
          {message && (
            <p role="alert" className="mt-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
              {message}
            </p>
          )}
          <div className="mt-6">
            <GoogleButton />
          </div>
          <p className="mt-6 flex items-start gap-2 text-xs text-ink-500 dark:text-ink-400">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden />
            We only receive your name, email and picture from Google. We never see your password.
          </p>
        </div>
      </div>
    </div>
  );
}
