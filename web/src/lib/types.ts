export type SourceTier = "official" | "established_news" | "exam_prep" | "unknown";

export type GenerateMode = "quick" | "deep";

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
  sourceTier?: SourceTier;
  tierLabel?: string;
};

export type QuickSource = {
  number: number;
  id: string;
  title: string;
  url: string;
  publisher: string;
  author: string | null;
  publishedAt: string | null;
  sourceTier: SourceTier;
  tierLabel: string;
  charsSent: number;
  charsTotal: number;
};

export type QuickCheckItem = {
  kind: "checker" | "number_check";
  severity: "warning" | "error";
  location: string;
  category: string;
  statement: string;
  issue: string;
  correction: string | null;
  citedSources: number[];
};

export type QuickDraft =
  | {
      mode: "quick";
      refused: true;
      refusalReason: string | null;
      modelId: string | null;
      modelCalls: number;
      totalAttempts: number;
      targetWords: number;
      durationSeconds: number;
      stageSeconds?: Record<string, number>;
      warnings: string[];
    }
  | {
      mode: "quick";
      refused: false;
      headline: string;
      genre: string;
      angle: string;
      paragraphs: string[];
      sources: QuickSource[];
      checkItems: QuickCheckItem[];
      wordCount: number;
      initialWordCount?: number;
      targetWords: number;
      modelId: string | null;
      checkerModelId: string | null;
      checkerFallbackUsed?: boolean;
      modelCalls: number;
      totalAttempts: number;
      expanded: boolean;
      expansionAttempted?: boolean;
      expansionReason?: string;
      missingFacts?: string[];
      durationSeconds: number;
      stageSeconds?: Record<string, number>;
      warnings: string[];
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
  mode?: GenerateMode;
  articles: Article[];
  discoveryWarnings: string[];
  package: Package | null;
  quickDraft: QuickDraft | null;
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
