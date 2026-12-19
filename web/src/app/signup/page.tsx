import type { Metadata } from "next";
import { getServerSession } from "next-auth";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AuthForm } from "@/components/auth/AuthForm";
import { AuthLayout } from "@/components/auth/AuthLayout";
import { authOptions } from "@/lib/auth";

export const metadata: Metadata = { title: "Create account" };

export default async function SignupPage() {
  const session = await getServerSession(authOptions);
  if (session?.user) redirect("/studio");

  return (
    <AuthLayout
      title="Create your account"
      subtitle="Start cross-checking news in minutes. Sign up with Google or with an email and password."
      footer={
        <>
          Already have an account?{" "}
          <Link href="/login" className="font-semibold text-brand-600 underline-offset-4 hover:underline dark:text-brand-300">Sign in</Link>
        </>
      }
    >
      <AuthForm mode="signup" />
    </AuthLayout>
  );
}
