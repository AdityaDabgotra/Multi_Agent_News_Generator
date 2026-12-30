import type { NextAuthOptions } from "next-auth";
import CredentialsProvider from "next-auth/providers/credentials";
import GoogleProvider from "next-auth/providers/google";
import { isAllowed } from "./allowlist";
import { clientIp, rateLimit } from "./rateLimit";
import { verifyCredentials } from "./users";
import { normalizeEmail, PASSWORD_MAX_BYTES, byteLength, validateEmail } from "./validation";

export { isAllowed };

const TEN_MINUTES = 10 * 60_000;

export const authOptions: NextAuthOptions = {
  providers: [
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID ?? "",
      clientSecret: process.env.GOOGLE_CLIENT_SECRET ?? "",
      authorization: { params: { prompt: "select_account" } },
    }),
    CredentialsProvider({
      name: "Email and password",
      credentials: {
        email: { label: "Email", type: "email" },
        password: { label: "Password", type: "password" },
      },
      async authorize(credentials, req) {
        const email = normalizeEmail(credentials?.email);
        const password = typeof credentials?.password === "string" ? credentials.password : "";
        if (validateEmail(email) || !password || byteLength(password) > PASSWORD_MAX_BYTES) return null;

        // Limit both the source and attempts against a single account across sources.
        const ip = clientIp(req?.headers);
        if (!rateLimit(`login:${ip}`, 40, TEN_MINUTES).ok || !rateLimit(`login-email:${email}`, 8, TEN_MINUTES).ok) {
          throw new Error("RateLimited");
        }

        try {
          const user = await verifyCredentials(email, password);
          return user ? { id: user.id, name: user.username, email: user.email } : null;
        } catch {
          console.error("[auth] sign-in lookup failed");
          throw new Error("ServiceUnavailable");
        }
      },
    }),
  ],
  session: { strategy: "jwt", maxAge: 60 * 60 * 24 * 7 },
  pages: { signIn: "/login", error: "/login" },
  callbacks: {
    async signIn({ profile, user, account }) {
      const verified = (profile as { email_verified?: boolean } | undefined)?.email_verified;
      if (account?.provider !== "credentials" && !(account?.provider === "google" && verified === true)) return false;
      return !validateEmail(normalizeEmail(user.email)) && isAllowed(user.email);
    },
    async jwt({ token, account }) {
      // Only a fresh successful sign-in establishes this claim. Never trust session updates.
      if (account) token.verifiedLogin = process.env.NODE_ENV === "production";
      return token;
    },
    async session({ session, token }) {
      // Reject legacy sessions and revoked accounts on every server-side session read.
      if (!isAllowed(token.email) || (process.env.NODE_ENV === "production" && token.verifiedLogin !== true)) {
        return { expires: session.expires };
      }
      return session;
    },
  },
};
