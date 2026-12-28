import colors from "tailwindcss/colors";
import type { Config } from "tailwindcss";

// Semantic tokens live in globals.css as space-separated RGB values (light + flat matte dark)
// so Tailwind can apply opacity without `dark:` twins on every surface.
const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ["Newsreader Variable", "Iowan Old Style", "Charter", "Georgia", "serif"],
        serif: ["Newsreader Variable", "Iowan Old Style", "Charter", "Georgia", "serif"],
        sans: ["Inter Variable", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ["IBM Plex Mono", "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      colors: {
        canvas: token("canvas"),
        surface: token("surface"),
        raised: token("raised"),
        fg: token("fg"),
        muted: token("muted"),
        line: token("line"),
        "rule-strong": token("rule-strong"),
        accent: token("accent"),
        "accent-hover": token("accent-hover"),
        sienna: token("sienna"),
        gold: token("gold"),
        brand: colors.blue,
      },
      boxShadow: {
        soft: "0 1px 2px rgb(var(--shadow) / .05)",
        lift: "0 2px 8px rgb(var(--shadow) / .08)",
        glow: "0 12px 40px rgb(var(--shadow) / .16)",
      },
      keyframes: {
        rise: { from: { opacity: "0", transform: "translateY(16px)" }, to: { opacity: "1", transform: "none" } },
        fade: { from: { opacity: "0" }, to: { opacity: "1" } },
        shimmer: { "100%": { transform: "translateX(100%)" } },
        grow: { from: { transform: "scaleX(0)" }, to: { transform: "scaleX(1)" } },
        indeterminate: { from: { transform: "translateX(-100%)" }, to: { transform: "translateX(300%)" } },
      },
      animation: {
        rise: "rise .55s cubic-bezier(.2,.7,.2,1) both",
        fade: "fade .25s ease-out both",
        grow: "grow .45s cubic-bezier(.2,.7,.2,1) both",
        indeterminate: "indeterminate 1.4s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};

export default config;
