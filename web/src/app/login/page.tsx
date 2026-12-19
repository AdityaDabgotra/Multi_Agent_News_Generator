import type { Metadata } from "next";
import { getServerSession } from "next-auth";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AuthForm } from "@/components/auth/AuthForm";
import { AuthLayout } from "@/components/auth/AuthLayout";
import { authOptions } from "@/lib/auth";

export const metadata: Metadata = { title: "Sign in" };

// Errors that come back in the address after a redirect (mostly from Google sign-in).
const MESSAGES: Record<string, string> = {
  AccessDenied: "That account is not on the allowed list. Try another account or ask the owner for access.",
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
    <AuthLayout
      title="Welcome back"
      subtitle="Sign in to open your studio. Your articles and checks stay private to your account."
      footer={
        <>
          New to Meridian?{" "}
          <Link href="/signup" className="font-semibold text-brand-600 underline-offset-4 hover:underline dark:text-brand-300">Create an account</Link>
        </>
      }
    >
      <AuthForm mode="login" initialError={message} />
    </AuthLayout>
  );
}
