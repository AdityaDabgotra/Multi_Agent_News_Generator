// Who may use the app. Kept free of imports so it can be unit-tested on its own.

function list(value: string | undefined): string[] {
  return (value ?? "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
}

type Env = Record<string, string | undefined>;

function accessPolicy(env: Env) {
  const emails = list(env.ALLOWED_EMAILS);
  const domain = (env.ALLOWED_DOMAIN ?? "").trim().toLowerCase().replace(/^@/, "");
  return { emails, domain, configured: emails.length > 0 || !!domain };
}

export function missingProductionAllowlist(env: Env = process.env): boolean {
  return env.NODE_ENV === "production" && !accessPolicy(env).configured;
}

/**
 * With ALLOWED_EMAILS or ALLOWED_DOMAIN set, only those accounts. With neither set, any Google
 * account is accepted while developing, but NOT in production: an open door would let strangers
 * spend the owner's model quota, so a production server must be told who is allowed.
 */
export function isAllowed(email: string | null | undefined, env: Env = process.env): boolean {
  if (!email) return false;
  const address = email.toLowerCase();
  const { emails, domain, configured } = accessPolicy(env);
  if (!configured) return env.NODE_ENV !== "production";
  return emails.includes(address) || (domain !== "" && address.endsWith(`@${domain}`));
}
