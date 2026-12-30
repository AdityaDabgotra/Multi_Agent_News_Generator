import { NextResponse, type NextRequest } from "next/server";
import { isAllowed } from "@/lib/allowlist";
import { validInvitation } from "@/lib/invitation";
import { readJsonBody, sameOrigin } from "@/lib/limits";
import { clientIp, rateLimit } from "@/lib/rateLimit";
import { createUser } from "@/lib/users";
import { validateSignup } from "@/lib/validation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 4_000;

function fail(status: number, error: string, fields?: Record<string, string>) {
  return NextResponse.json({ error, fields }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: NextRequest) {
  // Same rule as the API proxy: a form on another site may not create accounts here.
  if (!sameOrigin(request)) return fail(403, "Cross-site request.");

  const limit = rateLimit(`register:${clientIp(request.headers)}`, 10, 60 * 60_000);
  if (!limit.ok) return fail(429, `Too many sign-up attempts. Try again in ${Math.ceil(limit.retryAfterSeconds / 60)} min.`);

  const body = await readJsonBody(request, MAX_BODY_BYTES);
  if (body.status !== 200) return fail(body.status, body.error);
  const parsed = validateSignup(body.value);
  if (!parsed.ok) return fail(422, "Please fix the highlighted fields.", parsed.errors);
  const { username, email, password } = parsed.value;

  const emailVerified = validInvitation(process.env.NEXTAUTH_SECRET, email, body.value.invitation);
  if (!isAllowed(email) || (process.env.NODE_ENV === "production" && !emailVerified)) {
    return fail(403, "Ask the owner for a valid invitation for this email address.");
  }

  try {
    const result = await createUser({ username, email, password, emailVerified });
    if (!result.ok) return fail(409, "An account with this email already exists. Try signing in.", { email: "This email is already registered." });
    return NextResponse.json({ ok: true }, { status: 201, headers: { "Cache-Control": "no-store" } });
  } catch {
    console.error("[register] could not create the account");
    return fail(503, "We could not reach the account database. Please try again shortly.");
  }
}
