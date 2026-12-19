import { getServerSession } from "next-auth";
import { NextResponse, type NextRequest } from "next/server";
import { authOptions, isAllowed } from "@/lib/auth";
import { bodyTooLarge, MAX_BODY_BYTES } from "@/lib/limits";

export const dynamic = "force-dynamic";

// The only Python endpoints the browser may reach, through this proxy and nowhere else.
const ALLOWED: Record<string, readonly string[]> = {
  GET: ["state", "publishers", "article", "factcheck", "factcheck/report"],
  POST: ["discover", "summarize", "generate", "pitch", "factcheck"],
};

function json(status: number, error: string) {
  return NextResponse.json({ error }, { status });
}

async function forward(request: NextRequest, path: string[]) {
  const session = await getServerSession(authOptions);
  const email = session?.user?.email;
  if (!email || !isAllowed(email)) return json(401, "Please sign in.");

  const target = path.join("/");
  if (!ALLOWED[request.method]?.includes(target)) return json(404, "Not found.");

  // The cookie is SameSite=Lax already; this also refuses a cross-site POST outright.
  if (request.method === "POST") {
    const origin = request.headers.get("origin");
    if (origin && origin !== request.nextUrl.origin) return json(403, "Cross-site request.");
  }

  let body: string | undefined;
  if (request.method === "POST") {
    if (bodyTooLarge(request.headers.get("content-length"))) return json(413, "The request is too large.");
    body = await request.text();
    if (body.length > MAX_BODY_BYTES) return json(413, "The request is too large.");
  }

  const base = process.env.MERIDIAN_API_URL ?? "http://127.0.0.1:8001";
  const key = process.env.MERIDIAN_API_KEY ?? "";
  if (key.length < 32) return json(500, "MERIDIAN_API_KEY is not set (32+ characters).");

  const url = new URL(`/api/${target}`, base);
  request.nextUrl.searchParams.forEach((value, name) => url.searchParams.set(name, value));

  try {
    const upstream = await fetch(url, {
      method: request.method,
      headers: {
        "X-Meridian-Key": key,
        "X-Meridian-User": email,
        "Content-Type": "application/json",
      },
      body,
      signal: AbortSignal.timeout(30_000),
      cache: "no-store",
    });
    const text = await upstream.text();
    return new NextResponse(text, {
      status: upstream.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return json(502, "The Meridian API is not reachable. Start it with: python -m meridian.cli.api");
  }
}

type Context = { params: Promise<{ path: string[] }> };

export async function GET(request: NextRequest, { params }: Context) {
  return forward(request, (await params).path);
}

export async function POST(request: NextRequest, { params }: Context) {
  return forward(request, (await params).path);
}
