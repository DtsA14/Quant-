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
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

// Minimal FOUC-prevention script: syncs color-scheme & creates matching theme-color before first paint
const COLOR_SCHEME_INIT_SCRIPT = `
try {
  var saved = localStorage.getItem("color-scheme");
  var val = saved === "light" || saved === "dark" ? saved : "light dark";
  var cs = document.querySelector('meta[name="color-scheme"]');
  if (cs) cs.setAttribute("content", val);
  var isDark = val === "dark" || (val === "light dark" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  var existing = document.querySelectorAll('meta[name="theme-color"]');
  for (var i = 0; i < existing.length; i++) existing[i].remove();
  var tc = document.createElement("meta");
  tc.name = "theme-color";
  tc.content = isDark ? "#070b14" : "#ffffff";
  document.head.appendChild(tc);
} catch (e) {}
`.trim();

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" suppressHydrationWarning className={`${jakarta.variable} ${jetbrainsMono.variable}`}>
      <head>
        <meta name="color-scheme" content="light dark" />
        <meta name="mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-title" content="MoneyFlow" />
        <script dangerouslySetInnerHTML={{ __html: COLOR_SCHEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-screen font-sans antialiased selection:bg-emerald-500/25">
        <SwRegister />
        {children}
      </body>
    </html>
  );
}
