import type { Metadata, Viewport } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import { SwRegister } from "@/components/SwRegister";

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Money Flow Radar — Intelijen Arus Modal & Rotasi Aset",
  description: "Pantauan arus modal global, saham Indonesia, obligasi SBN, dan ringkasan harian untuk investor.",
  manifest: "/manifest.json",
  icons: {
    icon: "/icon.svg",
  },
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: "MoneyFlow",
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f4f6fa" },
    { media: "(prefers-color-scheme: dark)", color: "#070b14" },
  ],
  width: "device-width",
  initialScale: 1,
};

// Minimal FOUC-prevention script placed immediately after <meta name="color-scheme">
const COLOR_SCHEME_INIT_SCRIPT = `
try {
  var saved = localStorage.getItem("color-scheme");
  var val = saved === "light" || saved === "dark" ? saved : "light dark";
  var meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.setAttribute("content", val);
  var isDark = val === "dark" || (val === "light dark" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  var tc = document.querySelector('meta[name="theme-color"]');
  if (tc) tc.setAttribute("content", isDark ? "#070b14" : "#f4f6fa");
} catch (e) {}
`.trim();

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" suppressHydrationWarning className={`${jakarta.variable} ${jetbrainsMono.variable}`}>
      <head>
        <meta name="color-scheme" content="light dark" />
        <script dangerouslySetInnerHTML={{ __html: COLOR_SCHEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-screen font-sans antialiased selection:bg-emerald-500/25">
        <SwRegister />
        {children}
      </body>
    </html>
  );
}
