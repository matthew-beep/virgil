"use client";

import { useEffect, useState } from "react";

import { themes, type ThemeName, type ThemeTokens } from "./themes";

// Dev-only: flips the theme tokens on <html> so a theme can be tried on the real screens.
// "system" clears them, leaving the CSS defaults (which follow the OS setting).
// The choice is remembered per browser.
const STORAGE_KEY = "virgil-theme";
type Choice = ThemeName | "system";
const NAMES: Choice[] = ["system", ...(Object.keys(themes) as ThemeName[])];

export default function ThemeSwitcher() {
  const [theme, setTheme] = useState<Choice>("system");

  // localStorage only exists in the browser, so the saved choice is read after mount.
  useEffect(() => {
    const saved = read();
    if (saved) setTheme(saved);
  }, []);

  useEffect(() => apply(theme === "system" ? undefined : themes[theme], theme), [theme]);

  function choose(name: Choice) {
    setTheme(name);
    try {
      localStorage.setItem(STORAGE_KEY, name);
    } catch {
      // Storage blocked (private window); the switch still works for this page load.
    }
  }

  return (
    <div className="theme-switcher" role="group" aria-label="Theme">
      {NAMES.map((name) => (
        <button
          key={name}
          type="button"
          className={name === theme ? "active" : undefined}
          aria-pressed={name === theme}
          onClick={() => choose(name)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

function read(): Choice | undefined {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved && (NAMES as string[]).includes(saved) ? (saved as Choice) : undefined;
  } catch {
    return undefined;
  }
}

// Inline vars on <html> beat the :root rules in tokens/*.css. Without tokens, they're
// removed so the CSS defaults show again.
function apply(tokens: ThemeTokens | undefined, name: Choice) {
  const root = document.documentElement;
  for (const token of Object.keys(themes.light)) {
    if (tokens) root.style.setProperty(`--${token}`, tokens[token as keyof ThemeTokens]);
    else root.style.removeProperty(`--${token}`);
  }
  // Native controls and scrollbars follow the theme too.
  if (name === "system") root.style.removeProperty("color-scheme");
  else root.style.setProperty("color-scheme", name);
}
