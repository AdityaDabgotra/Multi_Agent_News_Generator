import type { Config } from "tailwindcss";

// Colours are semantic tokens: the real values live in globals.css as CSS variables, one set for
// light and one for dark, so components never need a `dark:` twin for surfaces or text.
const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter Variable", "Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        serif: ["Newsreader Variable", "Newsreader", "Iowan Old Style", "Charter", "Georgia", "serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      colors: {
        canvas: token("canvas"),
        surface: token("surface"),
        raised: token("raised"),
        fg: token("fg"),
        muted: token("muted"),
        line: token("line"),
        gold: token("gold"),
        brand: {
          50: "#f1f0ff", 100: "#e5e3ff", 200: "#cecaff", 300: "#b0a8ff", 400: "#8f82ff",
          500: "#7461fb", 600: "#6144f0", 700: "#5233d6", 800: "#432bad", 900: "#372888", 950: "#1f1660",
        },
      },
      boxShadow: {
        soft: "0 1px 2px rgb(var(--shadow) / .06), 0 12px 32px -14px rgb(var(--shadow) / .22)",
        lift: "0 2px 4px rgb(var(--shadow) / .08), 0 24px 56px -20px rgb(var(--brand) / .55)",
        glow: "0 0 0 1px rgb(var(--brand) / .45), 0 12px 44px -12px rgb(var(--brand) / .6)",
      },
      keyframes: {
        rise: { from: { opacity: "0", transform: "translateY(14px)" }, to: { opacity: "1", transform: "none" } },
        fade: { from: { opacity: "0" }, to: { opacity: "1" } },
        shimmer: { "100%": { transform: "translateX(100%)" } },
        float: { "0%,100%": { transform: "translateY(0)" }, "50%": { transform: "translateY(-8px)" } },
        drift: {
          from: { transform: "translate3d(0,0,0) scale(1)" },
          to: { transform: "translate3d(6vw,4vh,0) scale(1.12)" },
        },
        ping: { "75%,100%": { transform: "scale(2.2)", opacity: "0" } },
        grow: { from: { transform: "scaleX(0)" }, to: { transform: "scaleX(1)" } },
        indeterminate: { from: { transform: "translateX(-100%)" }, to: { transform: "translateX(300%)" } },
      },
      animation: {
        rise: "rise .6s cubic-bezier(.2,.7,.2,1) both",
        fade: "fade .5s ease-out both",
        float: "float 7s ease-in-out infinite",
        drift: "drift 26s ease-in-out infinite alternate",
        ping: "ping 2s cubic-bezier(0,0,.2,1) infinite",
        grow: "grow .9s cubic-bezier(.2,.7,.2,1) both",
        indeterminate: "indeterminate 1.4s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};

export default config;
