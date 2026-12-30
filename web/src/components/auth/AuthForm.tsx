"use client";

import clsx from "clsx";
import { ArrowRight, Eye, EyeOff, Lock, Mail, UserRound } from "lucide-react";
import { signIn } from "next-auth/react";
import { useRouter } from "next/navigation";
import { useId, useState, type ReactNode } from "react";
import { passwordStrength, normalizeEmail, validateEmail, validateSignup } from "@/lib/validation";
import { GoogleButton } from "../GoogleButton";
import { Banner, Spinner } from "../ui";

type Mode = "login" | "signup";
type Errors = { username?: string; email?: string; password?: string };

const SIGN_IN_ERRORS: Record<string, string> = {
  CredentialsSignin: "That email and password do not match. Check them and try again.",
  RateLimited: "Too many attempts. Please wait a few minutes before trying again.",
  AccessDenied: "That account is not on the allowed list. Ask the owner for access.",
  ServiceUnavailable: "We could not reach the account database. Please try again shortly.",
};

function Field({
  id, label, icon, error, children,
}: { id: string; label: string; icon: ReactNode; error?: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="label">{label}</label>
      <div className="group relative">
        <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted transition group-focus-within:text-brand-500">{icon}</span>
        {children}
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="mt-1.5 text-xs font-medium text-rose-600 dark:text-rose-400">{error}</p>
      )}
    </div>
  );
}

const STRENGTH = [
  { label: "", bar: "" },
  { label: "Weak", bar: "bg-rose-500" },
  { label: "Fair", bar: "bg-amber-500" },
  { label: "Good", bar: "bg-emerald-400" },
  { label: "Strong", bar: "bg-emerald-500" },
];

function StrengthMeter({ password }: { password: string }) {
  const level = passwordStrength(password);
  if (level === 0) return <p className="mt-1.5 text-xs text-muted">Use 8 or more characters. A short phrase works well.</p>;
  return (
    <div className="mt-2" aria-live="polite">
      <div className="flex gap-1.5" aria-hidden>
        {[1, 2, 3, 4].map((i) => (
          <span key={i} className={clsx("h-1.5 flex-1 rounded-full transition-colors duration-300", i <= level ? STRENGTH[level]?.bar : "bg-raised")} />
        ))}
      </div>
      <p className="mt-1.5 text-xs text-muted">
        Password strength: <span className="font-semibold text-fg">{STRENGTH[level]?.label}</span>
      </p>
    </div>
  );
}

export function AuthForm({ mode, initialError }: { mode: Mode; initialError?: string | null }) {
  const router = useRouter();
  const uid = useId();
  const signup = mode === "signup";
  const [username, setUsername] = useState("");
  const [invitation, setInvitation] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(initialError ?? null);
  const [busy, setBusy] = useState(false);

  const id = (name: string) => `${uid}-${name}`;

  async function finishSignIn() {
    const result = await signIn("credentials", { email: normalizeEmail(email), password, redirect: false });
    if (result?.error) {
      setFormError(SIGN_IN_ERRORS[result.error] ?? "Sign-in failed. Please try again.");
      return false;
    }
    router.replace("/studio");
    router.refresh();
    return true;
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setFormError(null);

    if (signup) {
      const parsed = validateSignup({ username, email, password });
      if (!parsed.ok) return setErrors(parsed.errors);
    } else {
      const next: Errors = {};
      const emailProblem = validateEmail(normalizeEmail(email));
      if (emailProblem) next.email = emailProblem;
      if (!password) next.password = "Enter your password.";
      if (next.email || next.password) return setErrors(next);
    }
    setErrors({});
    setBusy(true);
    try {
      if (signup) {
        const res = await fetch("/api/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, email, password, invitation: invitation.trim() }),
        });
        const data = (await res.json().catch(() => ({}))) as { error?: string; fields?: Errors };
        if (!res.ok) {
          setErrors(data.fields ?? {});
          setFormError(data.error ?? "We could not create the account. Please try again.");
          return;
        }
      }
      await finishSignIn();
    } catch {
      setFormError("Something went wrong. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <GoogleButton label={signup ? "Sign up with Google" : "Continue with Google"} />
      <div className="my-6 flex items-center gap-4 text-xs font-medium text-muted" role="separator">
        <span className="h-px flex-1 bg-line" /> or use your email <span className="h-px flex-1 bg-line" />
      </div>

      {formError && <div className="mb-5"><Banner tone="error">{formError}</Banner></div>}

      <form onSubmit={onSubmit} noValidate className="space-y-5">
        {signup && (
          <Field id={id("username")} label="Username" icon={<UserRound className="h-4 w-4" />} error={errors.username}>
            <input
              id={id("username")} name="username" type="text" autoComplete="username" maxLength={40}
              className="input !pl-10" placeholder="Your display name"
              value={username} onChange={(e) => setUsername(e.target.value)}
              aria-invalid={!!errors.username} aria-describedby={errors.username ? `${id("username")}-error` : undefined}
            />
          </Field>
        )}

        <Field id={id("email")} label="Email" icon={<Mail className="h-4 w-4" />} error={errors.email}>
          <input
            id={id("email")} name="email" type="email" inputMode="email" autoComplete="email" autoCapitalize="none" spellCheck={false}
            className="input !pl-10" placeholder="you@example.com"
            value={email} onChange={(e) => setEmail(e.target.value)}
            aria-invalid={!!errors.email} aria-describedby={errors.email ? `${id("email")}-error` : undefined}
          />
        </Field>

        <div>
          <Field id={id("password")} label="Password" icon={<Lock className="h-4 w-4" />} error={errors.password}>
            <input
              id={id("password")} name="password" type={show ? "text" : "password"}
              autoComplete={signup ? "new-password" : "current-password"}
              className="input !px-10" placeholder={signup ? "At least 8 characters" : "Your password"}
              value={password} onChange={(e) => setPassword(e.target.value)}
              aria-invalid={!!errors.password} aria-describedby={errors.password ? `${id("password")}-error` : undefined}
            />
            <button
              type="button" onClick={() => setShow(!show)} aria-pressed={show}
              aria-label={show ? "Hide password" : "Show password"}
              className="absolute right-1.5 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-lg text-muted transition hover:bg-raised hover:text-fg"
            >
              {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </Field>
          {signup && <StrengthMeter password={password} />}
        </div>

        {signup && process.env.NODE_ENV === "production" && (
          <Field id={id("invitation")} label="Invitation code" icon={<Lock className="h-4 w-4" />}>
            <input
              id={id("invitation")} type="text" autoComplete="one-time-code" required
              className="input !pl-10" placeholder="Code sent by the newsroom owner"
              value={invitation} onChange={(e) => setInvitation(e.target.value)}
            />
          </Field>
        )}
        <button type="submit" disabled={busy} className="btn-primary btn-lg w-full">
          {busy ? <Spinner className="h-5 w-5" /> : null}
          {busy ? (signup ? "Creating your account…" : "Signing you in…") : signup ? "Create account" : "Sign in"}
          {!busy && <ArrowRight className="h-4 w-4" aria-hidden />}
        </button>
      </form>
    </div>
  );
}
