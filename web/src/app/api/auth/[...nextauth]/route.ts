import NextAuth from "next-auth";
import { NextRequest, NextResponse } from "next/server";
import { authOptions } from "@/lib/auth";
import { readBody, readJsonBody, sameOrigin } from "@/lib/limits";

const handler = NextAuth(authOptions);
export { handler as GET };

export async function POST(request: NextRequest, context: { params: Promise<{ nextauth: string[] }> }) {
  if (!sameOrigin(request)) return NextResponse.json({ error: "Cross-site request." }, { status: 403 });
  const type = request.headers.get("content-type")?.split(";")[0]?.trim();
  if (type !== "application/json" && type !== "application/x-www-form-urlencoded") {
    return NextResponse.json({ error: "Unsupported content type." }, { status: 415 });
  }
  const read = type === "application/json" ? readJsonBody : readBody;
  const body = await read(request, 16_384);
  if (body.status !== 200) return NextResponse.json({ error: body.error }, { status: body.status });
  return handler(new NextRequest(request.url, {
    method: "POST", headers: request.headers, body: body.text,
  }), context);
}
