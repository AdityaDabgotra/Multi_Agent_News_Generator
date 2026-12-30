import { getServerSession } from "next-auth";
import { NextResponse, type NextRequest } from "next/server";
import { authOptions, isAllowed } from "@/lib/auth";
import { readJsonBody, sameOrigin } from "@/lib/limits";
import { rateLimit } from "@/lib/rateLimit";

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

  let body: string | undefined;
  if (request.method === "POST") {
    if (!sameOrigin(request)) return json(403, "Cross-site request.");
    const limit = rateLimit("action:" + email.toLowerCase(), 30, 10 * 60_000);
    if (!limit.ok) return json(429, "Too many actions. Please try again in a few minutes.");
    const input = await readJsonBody(request);
    if (input.status !== 200) return json(input.status, input.error);
    body = input.text;
  }

  const base = process.env.MERIDIAN_API_URL ?? "http://127.0.0.1:8001";
  const key = process.env.MERIDIAN_API_KEY ?? "";
  if (!/^[!-~]{32,}$/.test(key)) return json(500, "The server is not configured correctly.");

  try {
    const url = new URL(`/api/${target}`, base);
    if (!["127.0.0.1", "localhost"].includes(url.hostname) || !["http:", "https:"].includes(url.protocol)) {
      return json(500, "The server is not configured correctly.");
    }
    if (target === "article") url.searchParams.set("id", request.nextUrl.searchParams.get("id") ?? "");
    const upstream = await fetch(url, {
      redirect: "error",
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
    return json(502, "The Meridian API is temporarily unavailable.");
  }
}

type Context = { params: Promise<{ path: string[] }> };

export async function GET(request: NextRequest, { params }: Context) {
  return forward(request, (await params).path);
}

export async function POST(request: NextRequest, { params }: Context) {
  return forward(request, (await params).path);
}
