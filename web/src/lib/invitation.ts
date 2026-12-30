import { createHmac, timingSafeEqual } from "node:crypto";

const TTL_MS = 24 * 60 * 60_000;

function signature(secret: string, email: string, expires: number): string {
  return createHmac("sha256", secret)
    .update(JSON.stringify(["meridian:password-invite:v1", email, expires]))
    .digest("base64url");
}

export function createInvitation(secret: string, email: string, now = Date.now()): string {
  if (secret.length < 32) throw new Error("Set NEXTAUTH_SECRET to a strong random value (32+ characters).");
  const expires = now + TTL_MS;
  return String(expires) + "." + signature(secret, email, expires);
}

export function validInvitation(secret: string | undefined, email: string, code: unknown, now = Date.now()): boolean {
  if (!secret || secret.length < 32 || typeof code !== "string" || !/^\d{13}\.[\w-]{43}$/.test(code)) return false;
  const expires = Number(code.slice(0, 13));
  if (expires <= now || expires > now + TTL_MS) return false;
  return timingSafeEqual(Buffer.from(code.slice(14)), Buffer.from(signature(secret, email, expires)));
}
