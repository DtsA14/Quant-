import type { Metadata, Viewport } from "next";
import "./globals.css";
import { SwRegister } from "@/components/SwRegister";

export const metadata: Metadata = {
  title: "Global Money Flow & Capital Rotation Radar",
  description: "Terminal intelijen arus modal lintas aset & rotasi kapital deterministik (PRD v1.1 PWA).",
  manifest: "/manifest.json",
  icons: {
    icon: "/icon.svg",
  },
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "MacroRadar",
  },
};

export const viewport: Viewport = {
  themeColor: "#050911",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" className="dark">
      <body className="min-h-screen antialiased selection:bg-emerald-500/30 selection:text-emerald-200">
        <SwRegister />
        {children}
      </body>
    </html>
  );
}
