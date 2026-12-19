import { NextResponse, type NextRequest } from "next/server";
import { isAllowed } from "@/lib/allowlist";
import { clientIp, rateLimit } from "@/lib/rateLimit";
import { createUser } from "@/lib/users";
import { validateSignup } from "@/lib/validation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BODY_CHARS = 4_000;

function fail(status: number, error: string, fields?: Record<string, string>) {
  return NextResponse.json({ error, fields }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: NextRequest) {
  // Same rule as the API proxy: a form on another site may not create accounts here.
  const origin = request.headers.get("origin");
  if (origin && origin !== request.nextUrl.origin) return fail(403, "Cross-site request.");

  const limit = rateLimit(`register:${clientIp(request.headers)}`, 10, 60 * 60_000);
  if (!limit.ok) return fail(429, `Too many sign-up attempts. Try again in ${Math.ceil(limit.retryAfterSeconds / 60)} min.`);

  const raw = await request.text();
  if (raw.length > MAX_BODY_CHARS) return fail(413, "The request is too large.");
  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return fail(400, "That request was not valid.");
  }
  if (typeof body !== "object" || body === null) return fail(400, "That request was not valid.");

  const parsed = validateSignup(body as Record<string, unknown>);
  if (!parsed.ok) return fail(422, "Please fix the highlighted fields.", parsed.errors);
  const { username, email, password } = parsed.value;

  // Same guest list as Google sign-in, so a new account can never be refused at the next step.
  if (!isAllowed(email)) {
    return fail(403, "Sign-ups are limited to approved accounts. Ask the owner for access.");
  }

  try {
    const result = await createUser({ username, email, password });
    if (!result.ok) return fail(409, "An account with this email already exists. Try signing in.", { email: "This email is already registered." });
    return NextResponse.json({ ok: true }, { status: 201, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("[register] could not create the account:", error);
    return fail(503, "We could not reach the account database. Please try again shortly.");
  }
}
