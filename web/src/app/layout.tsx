import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
// Fonts ship with the app (no Google request), which keeps the strict font-src policy intact.
import "@fontsource-variable/inter";
import "@fontsource-variable/newsreader";
import "@fontsource-variable/newsreader/wght-italic.css";
import "./globals.css";
import { Providers } from "@/components/Providers";

export const metadata: Metadata = {
  title: { default: "Meridian: verified news from many sources", template: "%s · Meridian" },
  description:
    "Scan the web for a topic, cross-check every claim between independent sources, and publish a source-cited article.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f5f6fc" },
    { media: "(prefers-color-scheme: dark)", color: "#060713" },
  ],
};

// Runs before first paint so a dark theme never flashes white.
const themeScript = `try{var t=localStorage.getItem("theme");if(t==="dark"||(!t&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script suppressHydrationWarning dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body suppressHydrationWarning>
        <a
          href="#main"
          className="sr-only z-[100] rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
        >
          Skip to content
        </a>
        <div className="aurora" aria-hidden>
          <i />
        </div>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
