// Titles and hints for the numbered sections of the studio, in one place.
export const stepHeaderProps = {
  scan: { step: 1, title: "Scan the web", hint: "Enter a topic and Meridian will find full articles about it." },
  articles: { step: 2, title: "Choose your sources", hint: "Tick the articles to use. Claims are cross-checked between the ones you pick." },
  generate: { step: 3, title: "Generate the article", hint: "Claims are extracted, cross-checked and written up with their sources." },
  article: { step: 4, title: "Your article", hint: "Review the verdicts before you rely on anything below." },
  pitch: { step: 5, title: "Pitch it to editors", hint: "Drafts a tailored pitch for each desk. Nothing is sent automatically." },
} as const;
