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
  let meta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
  if (!meta) {
    meta = document.createElement("meta");
    meta.name = "color-scheme";
    document.head.appendChild(meta);
  }
  meta.setAttribute("content", content);

  const themeMetas = document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]');
  const colorHex = resolved === "dark" ? "#070b14" : "#f4f6fa";
  if (themeMetas.length > 0) {
    themeMetas.forEach((m) => {
      if (!m.media || (pref !== "system")) {
        m.setAttribute("content", colorHex);
      }
    });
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

  const setThemePreference = useCallback(
    (next: ThemePreference) => {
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
    },
    []
  );

  return {
    preference,
    systemTheme,
    resolvedTheme,
    setThemePreference,
  };
}
