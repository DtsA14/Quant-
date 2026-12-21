"use client";

import { useCallback, useEffect, useState } from "react";

export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

const STORAGE_KEY = "color-scheme";

function readStoredPreference(): ThemePreference {
  if (typeof window === "undefined") return "system";
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === "light" || raw === "dark") return raw;
  } catch {
    // ignore blocked storage
  }
  return "system";
}

function getSystemTheme(): ResolvedTheme {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return "dark";
  }
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function syncDocumentColorScheme(pref: ThemePreference, resolved: ResolvedTheme) {
  if (typeof document === "undefined") return;
  const content = pref === "system" ? "light dark" : pref;

  // Keep a single clean <meta name="color-scheme"> element in <head>
  const csMetas = Array.from(document.querySelectorAll<HTMLMetaElement>('meta[name="color-scheme"]'));
  if (csMetas.length === 0) {
    const m = document.createElement("meta");
    m.name = "color-scheme";
    m.content = content;
    document.head.appendChild(m);
  } else {
    csMetas[0].setAttribute("content", content);
    for (let i = 1; i < csMetas.length; i++) {
      csMetas[i].remove();
    }
  }

  // Keep a single clean <meta name="theme-color"> without conflicting media queries so iOS status bar repaints reliably
  const colorHex = resolved === "dark" ? "#070b14" : "#f4f6fa";
  const themeMetas = Array.from(document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]'));
  if (themeMetas.length === 0) {
    const tm = document.createElement("meta");
    tm.name = "theme-color";
    tm.content = colorHex;
    document.head.appendChild(tm);
  } else {
    themeMetas[0].removeAttribute("media");
    themeMetas[0].setAttribute("content", colorHex);
    for (let i = 1; i < themeMetas.length; i++) {
      themeMetas[i].remove();
    }
  }
}

export function useThemePreference() {
  const [preference, setPreferenceState] = useState<ThemePreference>("system");
  const [systemTheme, setSystemTheme] = useState<ResolvedTheme>("dark");

  const resolvedTheme: ResolvedTheme = preference === "system" ? systemTheme : preference;

  useEffect(() => {
    const initialPref = readStoredPreference();
    const initialSys = getSystemTheme();
    setPreferenceState(initialPref);
    setSystemTheme(initialSys);
    syncDocumentColorScheme(initialPref, initialPref === "system" ? initialSys : initialPref);

    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystemChange = (e: MediaQueryListEvent) => {
      const nextSys: ResolvedTheme = e.matches ? "dark" : "light";
      setSystemTheme(nextSys);
      const curPref = readStoredPreference();
      syncDocumentColorScheme(curPref, curPref === "system" ? nextSys : curPref);
    };

    const onStorage = (e: StorageEvent) => {
      if (e.key !== STORAGE_KEY && e.key !== null) return;
      const nextPref = readStoredPreference();
      const curSys = getSystemTheme();
      setPreferenceState(nextPref);
      setSystemTheme(curSys);
      syncDocumentColorScheme(nextPref, nextPref === "system" ? curSys : nextPref);
    };

    mq.addEventListener("change", onSystemChange);
    window.addEventListener("storage", onStorage);
    return () => {
      mq.removeEventListener("change", onSystemChange);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const setThemePreference = useCallback((next: ThemePreference) => {
    setPreferenceState(next);
    try {
      if (next === "system") {
        localStorage.removeItem(STORAGE_KEY);
      } else {
        localStorage.setItem(STORAGE_KEY, next);
      }
    } catch {
      // still apply visually even if storage is blocked
    }
    const nextResolved: ResolvedTheme = next === "system" ? getSystemTheme() : next;
    syncDocumentColorScheme(next, nextResolved);
  }, []);

  return {
    preference,
    systemTheme,
    resolvedTheme,
    setThemePreference,
  };
}
