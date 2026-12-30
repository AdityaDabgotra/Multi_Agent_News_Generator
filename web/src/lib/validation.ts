// Sign-up and sign-in input rules. No imports, so the browser, the server and the tests share them.

export const USERNAME_MIN = 2;
export const USERNAME_MAX = 40;
export const PASSWORD_MIN = 8;
/** bcrypt only reads the first 72 bytes of a password; longer input would be silently cut. */
export const PASSWORD_MAX_BYTES = 72;

export type SignupInput = { username: string; email: string; password: string };
export type FieldErrors = Partial<Record<keyof SignupInput, string>>;

export function normalizeEmail(value: unknown): string {
  return typeof value === "string" ? value.trim().toLowerCase() : "";
}

export function normalizeUsername(value: unknown): string {
  return typeof value === "string" ? value.trim().replace(/\s+/g, " ") : "";
}

// The backend receives this identity in an ASCII HTTP header.
const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,63}$/;
const USERNAME_RE = /^[\p{L}\p{N}][\p{L}\p{M}\p{N} ._'-]*$/u; // \p{M}: vowel signs in Hindi, Tamil and similar scripts

export function validateEmail(email: string): string | null {
  if (!email) return "Enter your email address.";
  if (email.length > 254 || !EMAIL_RE.test(email)) return "Enter a valid email address.";
  return null;
}

export function validateUsername(username: string): string | null {
  if (!username) return "Choose a username.";
  if (username.length < USERNAME_MIN) return `Use at least ${USERNAME_MIN} characters.`;
  if (username.length > USERNAME_MAX) return `Use ${USERNAME_MAX} characters or fewer.`;
  if (!USERNAME_RE.test(username)) return "Use letters, numbers, spaces, dots, dashes or underscores.";
  return null;
}

export function byteLength(value: string): number {
  return new TextEncoder().encode(value).length;
}

export function validatePassword(password: string): string | null {
  if (!password) return "Enter a password.";
  if (password.length < PASSWORD_MIN) return `Use at least ${PASSWORD_MIN} characters.`;
  if (byteLength(password) > PASSWORD_MAX_BYTES) return `Use at most ${PASSWORD_MAX_BYTES} bytes (about 72 characters).`;
  if (password.trim().length === 0) return "A password cannot be only spaces.";
  return null;
}

/** 0 (empty) to 4 (strong). Only a hint for the meter; the real rule is validatePassword. */
export function passwordStrength(password: string): 0 | 1 | 2 | 3 | 4 {
  if (!password) return 0;
  let score = 0;
  if (password.length >= PASSWORD_MIN) score++;
  if (password.length >= 12) score++;
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score++;
  if (/\d/.test(password) && /[^A-Za-z0-9]/.test(password)) score++;
  if (password.length < PASSWORD_MIN) return 1;
  return Math.max(1, Math.min(4, score)) as 1 | 2 | 3 | 4;
}

export function validateSignup(
  input: Record<string, unknown>,
): { ok: true; value: SignupInput } | { ok: false; errors: FieldErrors } {
  const username = normalizeUsername(input.username);
  const email = normalizeEmail(input.email);
  const password = typeof input.password === "string" ? input.password : "";
  const errors: FieldErrors = {};
  const u = validateUsername(username);
  const e = validateEmail(email);
  const p = validatePassword(password);
  if (u) errors.username = u;
  if (e) errors.email = e;
  if (p) errors.password = p;
  return Object.keys(errors).length > 0 ? { ok: false, errors } : { ok: true, value: { username, email, password } };
}
