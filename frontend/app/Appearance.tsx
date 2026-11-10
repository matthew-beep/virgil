"use client";

import { createContext, useContext, useEffect, useLayoutEffect, useMemo, useState } from "react";

import { BACKGROUNDS, DEFAULT_BACKGROUND, type Art } from "./backgrounds";
import {
  APPEARANCE_STORAGE_KEY,
  THEME_STORAGE_KEY,
  type SavedAppearance,
  type ThemeChoice,
  type ThemeName,
} from "./themes";

// Theme, background, opacity, fills and the sidebar's state: remembered per browser, like a window
// size, not per account. Lives here rather than in hooks/ because it's only about this
// screen and touches the DOM and localStorage.

// The art is a night scene, so the light theme lets the paper win (see tokens.css).
export const DEFAULT_ART_OPACITY: Record<ThemeName, number> = { dark: 70, light: 30 };
export const DEFAULT_SIDEBAR_FILL: Record<ThemeName, number> = { dark: 70, light: 80 };
export const DEFAULT_CARD_FILL = 80;

type Appearance = {
  // False until the saved values are read, so the wrong art never starts loading.
  ready: boolean;
  themeChoice: ThemeChoice;
  theme: ThemeName;
  setThemeChoice: (choice: ThemeChoice) => void;
  art: Art | null;
  setBackground: (id: string) => void;
  artOpacity: number;
  setArtOpacity: (value: number) => void;
  sidebarFill: number;
  setSidebarFill: (value: number) => void;
  cardFill: number;
  setCardFill: (value: number) => void;
  moving: boolean;
  setMoving: (moving: boolean) => void;
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (collapsed: boolean) => void;
};

const AppearanceContext = createContext<Appearance | null>(null);

export function useAppearance() {
  const value = useContext(AppearanceContext);
  if (!value) throw new Error("useAppearance needs an AppearanceProvider");
  return value;
}

export function AppearanceProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const [themeChoice, setChoice] = useState<ThemeChoice>("system");
  // What the OS prefers. Only used while the choice is "system". Derived rather
  // than stored as the theme itself, so an OS reading can't override an
  // explicit choice (it used to, on load, when the OS was light and the choice dark).
  const [systemTheme, setSystemTheme] = useState<ThemeName>("dark");
  const theme: ThemeName = themeChoice === "system" ? systemTheme : themeChoice;
  const [saved, setSaved] = useState<SavedAppearance>({});

  // localStorage only exists in the browser, so it's read after mount. themeScript has
  // already applied it. A layout effect, so controls are right before paint.
  useLayoutEffect(() => {
    setChoice(readChoice());
    setSystemTheme(osTheme());
    setSaved(readSaved());
    setReady(true);
  }, []);

  // The OS setting, kept current so "system" follows it when it changes.
  useEffect(() => {
    const os = window.matchMedia("(prefers-color-scheme: light)");
    const follow = () => setSystemTheme(osTheme());
    os.addEventListener("change", follow);
    return () => os.removeEventListener("change", follow);
  }, []);

  const artOpacity = saved.artOpacity?.[theme] ?? DEFAULT_ART_OPACITY[theme];
  const sidebarFill = saved.sidebarFill ?? DEFAULT_SIDEBAR_FILL[theme];
  const cardFill = saved.cardFill ?? DEFAULT_CARD_FILL;
  const sidebarCollapsed = saved.sidebarCollapsed ?? false;

  useLayoutEffect(() => {
    if (!ready) return;
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.style.setProperty("--art-opacity", String(artOpacity / 100));
    root.style.setProperty("--sidebar-fill", String(sidebarFill / 100));
    root.style.setProperty("--card-fill", String(cardFill / 100));
    root.dataset.sidebar = sidebarCollapsed ? "collapsed" : "expanded";
  }, [ready, theme, artOpacity, sidebarFill, cardFill, sidebarCollapsed]);

  const value = useMemo<Appearance>(() => {
    function update(patch: SavedAppearance) {
      const next = { ...saved, ...patch };
      setSaved(next);
      write(APPEARANCE_STORAGE_KEY, JSON.stringify(next));
    }
    const id = saved.background ?? DEFAULT_BACKGROUND;
    return {
      ready,
      themeChoice,
      theme,
      setThemeChoice(choice) {
        setChoice(choice);
        write(THEME_STORAGE_KEY, choice);
      },
      art: id === "none" ? null : (BACKGROUNDS.find((a) => a.id === id) ?? null),
      setBackground: (background) => update({ background }),
      artOpacity,
      setArtOpacity: (opacity) => update({ artOpacity: { ...saved.artOpacity, [theme]: opacity } }),
      sidebarFill,
      setSidebarFill: (fill) => update({ sidebarFill: fill }),
      cardFill,
      setCardFill: (fill) => update({ cardFill: fill }),
      moving: saved.moving ?? true,
      setMoving: (moving) => update({ moving }),
      sidebarCollapsed,
      setSidebarCollapsed: (collapsed) => update({ sidebarCollapsed: collapsed }),
    };
  }, [ready, themeChoice, theme, saved, artOpacity, sidebarFill, cardFill, sidebarCollapsed]);

  return <AppearanceContext.Provider value={value}>{children}</AppearanceContext.Provider>;
}

function readChoice(): ThemeChoice {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    return saved === "light" || saved === "dark" ? saved : "system";
  } catch {
    return "system";
  }
}

function osTheme(): ThemeName {
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function readSaved(): SavedAppearance {
  try {
    return JSON.parse(localStorage.getItem(APPEARANCE_STORAGE_KEY) ?? "{}") as SavedAppearance;
  } catch {
    return {};
  }
}

function write(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage blocked (private window); the change still works for this page load.
  }
}
