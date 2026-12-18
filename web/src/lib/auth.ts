import type { NextAuthOptions } from "next-auth";
import GoogleProvider from "next-auth/providers/google";

function list(value: string | undefined): string[] {
  return (value ?? "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
}

/** Who may sign in. With neither list set, any verified Google account may. */
export function isAllowed(email: string | null | undefined): boolean {
  if (!email) return false;
  const address = email.toLowerCase();
  const emails = list(process.env.ALLOWED_EMAILS);
  const domain = (process.env.ALLOWED_DOMAIN ?? "").trim().toLowerCase().replace(/^@/, "");
  if (emails.length === 0 && !domain) return true;
  return emails.includes(address) || (domain !== "" && address.endsWith(`@${domain}`));
}

export const authOptions: NextAuthOptions = {
  providers: [
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID ?? "",
      clientSecret: process.env.GOOGLE_CLIENT_SECRET ?? "",
      authorization: { params: { prompt: "select_account" } },
    }),
  ],
  session: { strategy: "jwt", maxAge: 60 * 60 * 24 * 7 },
  pages: { signIn: "/login", error: "/login" },
  callbacks: {
    async signIn({ profile, user }) {
      const verified = (profile as { email_verified?: boolean } | undefined)?.email_verified;
      if (verified === false) return false;
      return isAllowed(user.email); // false sends the person back to /login?error=AccessDenied
    },
  },
};
