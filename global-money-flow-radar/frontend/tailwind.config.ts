import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        terminal: {
          bg: "#050911",
          panel: "#0b1220",
          card: "#10192b",
          border: "#1e2c45",
        },
      },
    },
  },
  plugins: [],
};
export default config;
