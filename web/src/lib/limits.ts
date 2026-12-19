/** Largest request body the proxy will read; the Python API refuses anything above this too. */
export const MAX_BODY_BYTES = 200_000;

export function bodyTooLarge(contentLength: string | null): boolean {
  if (contentLength === null) return false; // the text length is checked after reading
  const n = Number(contentLength);
  return !Number.isFinite(n) || n < 0 || n > MAX_BODY_BYTES;
}
