// A small fixed-window limiter kept in memory. It slows down password guessing and sign-up spam on
// one server process; behind several instances use a shared store (Redis, Upstash) instead.

type Bucket = { count: number; resetAt: number };
const buckets = new Map<string, Bucket>();

export function rateLimit(
  key: string,
  limit: number,
  windowMs: number,
  now: number = Date.now(),
): { ok: boolean; retryAfterSeconds: number } {
  if (buckets.size > 5000) {
    for (const [k, b] of buckets) if (b.resetAt <= now) buckets.delete(k);
  }
  const bucket = buckets.get(key);
  if (!bucket || bucket.resetAt <= now) {
    buckets.set(key, { count: 1, resetAt: now + windowMs });
    return { ok: true, retryAfterSeconds: 0 };
  }
  bucket.count += 1;
  return bucket.count <= limit
    ? { ok: true, retryAfterSeconds: 0 }
    : { ok: false, retryAfterSeconds: Math.max(1, Math.ceil((bucket.resetAt - now) / 1000)) };
}

/** The caller's address as seen by the reverse proxy; only used as a rate-limit key. */
export function clientIp(headers: Headers | Record<string, unknown> | undefined): string {
  if (!headers) return "unknown";
  const read = (name: string): string => {
    if (headers instanceof Headers) return headers.get(name) ?? "";
    const v = headers[name];
    return typeof v === "string" ? v : "";
  };
  return (read("x-forwarded-for").split(",")[0] || read("x-real-ip") || "unknown").trim();
}
