// Who may use the app. Kept free of imports so it can be unit-tested on its own.

function list(value: string | undefined): string[] {
  return (value ?? "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
}

type Env = Record<string, string | undefined>;

/**
 * With ALLOWED_EMAILS or ALLOWED_DOMAIN set, only those accounts. With neither set, any Google
 * account is accepted while developing, but NOT in production: an open door would let strangers
 * spend the owner's model quota, so a production server must be told who is allowed.
 */
export function isAllowed(email: string | null | undefined, env: Env = process.env): boolean {
  if (!email) return false;
  const address = email.toLowerCase();
  const emails = list(env.ALLOWED_EMAILS);
  const domain = (env.ALLOWED_DOMAIN ?? "").trim().toLowerCase().replace(/^@/, "");
  if (emails.length === 0 && !domain) return env.NODE_ENV !== "production";
  return emails.includes(address) || (domain !== "" && address.endsWith(`@${domain}`));
}
