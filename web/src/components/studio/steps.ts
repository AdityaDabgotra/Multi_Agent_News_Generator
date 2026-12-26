// Titles and hints for the numbered sections of the studio, in one place.
export const stepHeaderProps = {
  scan: { step: 1, title: "Scan the web", hint: "Enter a topic and Meridian will find full articles about it." },
  articles: { step: 2, title: "Choose your sources", hint: "Tick the articles to use. Each site is labeled by source type; none are dropped." },
  generate: { step: 3, title: "Generate the article", hint: "Pick Quick draft for a fast cited story or Deep verify for claim-by-claim checks." },
  article: { step: 4, title: "Your article", hint: "Review the source links and flagged checks before publishing." },
  pitch: { step: 5, title: "Pitch it to editors", hint: "Drafts a tailored pitch for each desk. Nothing is sent automatically." },
} as const;
