export type Article = {
  id: string;
  title: string;
  url: string;
  publisher: string;
  author: string | null;
  publishedAt: string | null;
  chars: number;
  summary: string | null;
  keyPoints: string[];
};

export type Source = {
  publisher: string;
  url: string;
  stance: "supports" | "refutes" | "context" | "irrelevant";
  quote: string;
  origin: boolean;
};

export type Verdict = { claim: string; label: string; sources: Source[] };

export type Sentence = { text: string; kind: string };

export type Package =
  | { refused: true; refusalReason: string | null; warnings: string[] }
  | {
      refused: false;
      headline: string;
      genre: string;
      status: string;
      decision: string;
      revisions: number;
      sentences: Sentence[];
      unknowns: string[];
      ledger: Verdict[];
      warnings: string[];
    };

export type Pitch = {
  publisher: string;
  desk: string;
  status: string;
  subject: string;
  hook: string;
  body: string;
  words: number;
  email: string | null;
  portal: string | null;
  mailto: string | null;
  detail: string;
};

export type Task = { kind: string; state: "running" | "done" | "error"; error: string | null; seconds: number };

export type StudioState = {
  topic: string;
  message: string | null;
  articles: Article[];
  discoveryWarnings: string[];
  package: Package | null;
  selectedIds: string[];
  pitches: Pitch[];
  task: Task | null;
};

export type Publisher = { id: string; name: string; desk: string; contact: string };

export type FactCheck = {
  status: "idle" | "running" | "done" | "failed";
  source?: string;
  log?: string;
  hasReport?: boolean;
};
