// A small fixed-window limiter kept in memory. It slows down password guessing and sign-up spam on
// one server process; behind several instances use a shared store (Redis, Upstash) instead.

import { isIP } from "node:net";

type Bucket = { count: number; resetAt: number };
const buckets = new Map<string, Bucket>();
const MAX_BUCKETS = 5000;
let nextSweep = 0;

export function rateLimit(
  key: string,
  limit: number,
  windowMs: number,
  now: number = Date.now(),
): { ok: boolean; retryAfterSeconds: number } {
  if (buckets.size >= MAX_BUCKETS && now >= nextSweep) {
    for (const [k, b] of buckets) if (b.resetAt <= now) buckets.delete(k);
    nextSweep = now + 10_000;
  }
  const bucket = buckets.get(key);
  if (!bucket || bucket.resetAt <= now) {
    if (!bucket && buckets.size >= MAX_BUCKETS) return { ok: false, retryAfterSeconds: 10 };
    buckets.set(key, { count: 1, resetAt: now + windowMs });
    return { ok: true, retryAfterSeconds: 0 };
  }
  bucket.count += 1;
  return bucket.count <= limit
    ? { ok: true, retryAfterSeconds: 0 }
    : { ok: false, retryAfterSeconds: Math.max(1, Math.ceil((bucket.resetAt - now) / 1000)) };
}

/** Only trust a proxy that replaces X-Real-IP and is the sole route to Next.js. */
export function clientIp(
  headers: Headers | Record<string, unknown> | undefined,
  trustProxy = process.env.TRUST_PROXY === "true",
): string {
  if (!headers || !trustProxy) return "unknown";
  const value = headers instanceof Headers ? headers.get("x-real-ip") : headers["x-real-ip"];
  return typeof value === "string" && isIP(value) ? value : "unknown";
}
