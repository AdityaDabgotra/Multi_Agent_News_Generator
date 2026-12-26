import type { FactCheck, GenerateMode, Publisher, StudioState } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function call<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/backend/${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Could not reach the server. Check your connection.", 0);
  }
  if (response.status === 401 && typeof window !== "undefined") {
    window.location.href = "/login";
  }
  const data: unknown = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = (data as { error?: string }).error ?? `Request failed (${response.status}).`;
    throw new ApiError(message, response.status);
  }
  return data as T;
}

export const api = {
  state: () => call<StudioState>("GET", "state"),
  publishers: () => call<Publisher[]>("GET", "publishers"),
  articleText: (id: string) => call<{ text: string }>("GET", `article?id=${encodeURIComponent(id)}`),
  discover: (topic: string, maxPages: number) => call("POST", "discover", { topic, maxPages }),
  summarize: (id: string) => call("POST", "summarize", { id }),
  generate: (selected: string[], genre: string, angle: string, words: number, mode: GenerateMode) =>
    call("POST", "generate", { selected, genre, angle, words, mode }),
  pitch: (body: {
    publisherIds: string[];
    note: string;
    customName: string;
    customEmail: string;
    customPortal: string;
  }) => call("POST", "pitch", body),
  factcheck: () => call<FactCheck>("GET", "factcheck"),
  startFactcheck: (url: string, text: string, maxClaims: number) =>
    call("POST", "factcheck", { url, text, maxClaims }),
  factcheckReport: () => call<{ html: string }>("GET", "factcheck/report"),
};
