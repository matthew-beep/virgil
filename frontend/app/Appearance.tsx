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

// Theme, background, opacity and panel fill: remembered per browser, like a window
// size, not per account. Lives here rather than in hooks/ because it's only about this
// screen and touches the DOM and localStorage.

// The art is a night scene, so the light theme lets the paper win (see tokens.css).
export const DEFAULT_ART_OPACITY: Record<ThemeName, number> = { dark: 70, light: 30 };
export const DEFAULT_PANEL_FILL = 94;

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
  panelFill: number;
  setPanelFill: (value: number) => void;
  moving: boolean;
  setMoving: (moving: boolean) => void;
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
  const [theme, setTheme] = useState<ThemeName>("dark");
  const [saved, setSaved] = useState<SavedAppearance>({});

  // localStorage only exists in the browser, so it's read after mount. themeScript has
  // already applied it. A layout effect, so controls are right before paint.
  useLayoutEffect(() => {
    setChoice(readChoice());
    setTheme(document.documentElement.dataset.theme === "light" ? "light" : "dark");
    setSaved(readSaved());
    setReady(true);
  }, []);

  // "system" follows the OS setting, including when it changes.
  useEffect(() => {
    if (themeChoice !== "system") return;
    const os = window.matchMedia("(prefers-color-scheme: light)");
    const follow = () => setTheme(os.matches ? "light" : "dark");
    follow();
    os.addEventListener("change", follow);
    return () => os.removeEventListener("change", follow);
  }, [themeChoice]);

  const artOpacity = saved.artOpacity?.[theme] ?? DEFAULT_ART_OPACITY[theme];
  const panelFill = saved.panelFill ?? DEFAULT_PANEL_FILL;

  useLayoutEffect(() => {
    if (!ready) return;
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.style.setProperty("--art-opacity", String(artOpacity / 100));
    root.style.setProperty("--panel-fill", String(panelFill / 100));
  }, [ready, theme, artOpacity, panelFill]);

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
        if (choice !== "system") setTheme(choice);
        write(THEME_STORAGE_KEY, choice);
      },
      art: id === "none" ? null : (BACKGROUNDS.find((a) => a.id === id) ?? null),
      setBackground: (background) => update({ background }),
      artOpacity,
      setArtOpacity: (opacity) => update({ artOpacity: { ...saved.artOpacity, [theme]: opacity } }),
      panelFill,
      setPanelFill: (fill) => update({ panelFill: fill }),
      moving: saved.moving ?? true,
      setMoving: (moving) => update({ moving }),
    };
  }, [ready, themeChoice, theme, saved, artOpacity, panelFill]);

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
