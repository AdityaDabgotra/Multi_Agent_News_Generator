import { withAuth, type NextRequestWithAuth } from "next-auth/middleware";
import { NextResponse } from "next/server";

export default async function middleware(request: NextRequestWithAuth) {
  if (/^\/(studio|factcheck)(\/|$)/.test(request.nextUrl.pathname)) {
    const redirect = await withAuth(request, { pages: { signIn: "/login" } });
    if (redirect) return redirect;
  }

  const dev = process.env.NODE_ENV !== "production";
  const nonce = btoa(crypto.randomUUID());
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https://lh3.googleusercontent.com",
    "font-src 'self' data:",
    `connect-src 'self'${dev ? " ws://localhost:* ws://127.0.0.1:*" : ""}`,
    "frame-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self' https://accounts.google.com",
    "frame-ancestors 'none'",
  ].join("; ");

  // Next's renderer reads the request CSP to nonce its own scripts.
  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", csp);
  headers.set("x-nonce", nonce);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

// The API checks the session inside the route so expired logins get JSON 401 responses.
export const config = {
  matcher: ["/((?!api/|_next/|favicon.ico|icon.svg|.*\\.webp$).*)"],
};
