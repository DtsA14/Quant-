import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "-apple-system", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        terminal: {
          bg: "#070b14",
          panel: "#0d1424",
          card: "#111b2e",
          border: "rgba(148, 163, 184, 0.16)",
        },
      },
    },
  },
  plugins: [],
};
export default config;
