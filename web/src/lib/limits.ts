/** Largest request body the proxy will read; the Python API refuses anything above this too. */
export const MAX_BODY_BYTES = 200_000;

export function bodyTooLarge(contentLength: string | null, limit = MAX_BODY_BYTES): boolean {
  return contentLength !== null && (!/^\d+$/.test(contentLength) || Number(contentLength) > limit);
}

/** Count bytes even when a client streams the body without declaring its length. */
export async function readBody(request: Request, limit: number) {
  const headers = request.headers;
  const tooLarge = { status: 413, error: "The request is too large." } as const;
  if (bodyTooLarge(headers.get("content-length"), limit)) return tooLarge;
  const reader = request.body?.getReader();
  const invalid = { status: 400, error: "Invalid request body." } as const;
  if (!reader) return invalid;
  try {
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let total = 0;
    let text = "";
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      total += chunk.value.byteLength;
      if (total > limit) return tooLarge;
      text += decoder.decode(chunk.value, { stream: true });
    }
    return { status: 200, text: text + decoder.decode() } as const;
  } catch {
    return invalid;
  } finally {
    void reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export async function readJsonBody(request: Request, limit = MAX_BODY_BYTES) {
  if (request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase() !== "application/json") {
    return { status: 415, error: "Send JSON." } as const;
  }
  const body = await readBody(request, limit);
  if (body.status !== 200) return body;
  const invalid = { status: 400, error: "Invalid JSON object." } as const;
  try {
    const value: unknown = JSON.parse(body.text);
    if (!value || typeof value !== "object" || Array.isArray(value)) return invalid;
    return { ...body, value: value as Record<string, unknown> };
  } catch {
    return invalid;
  }
}

export function sameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  const expected = process.env.NEXTAUTH_URL || request.url;
  return request.headers.get("sec-fetch-site") !== "cross-site" && (!origin || origin === new URL(expected).origin);
}
