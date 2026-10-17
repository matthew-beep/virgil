"use client";

import { useEffect, useState } from "react";

import { themes, type ThemeName, type ThemeTokens } from "./themes";

// Dev-only: flips the color tokens on <html> so a theme can be tried on the real screens.
// The choice is remembered per browser.
const STORAGE_KEY = "virgil-theme";
const NAMES = Object.keys(themes) as ThemeName[];

export default function ThemeSwitcher() {
  const [theme, setTheme] = useState<ThemeName>("aurora");

  // localStorage only exists in the browser, so the saved choice is read after mount.
  useEffect(() => {
    const saved = read();
    if (saved) setTheme(saved);
  }, []);

  useEffect(() => apply(themes[theme]), [theme]);

  function choose(name: ThemeName) {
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

function read(): ThemeName | undefined {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved && saved in themes ? (saved as ThemeName) : undefined;
  } catch {
    return undefined;
  }
}

// Inline vars on <html> beat the :root rules in colors.css.
function apply(tokens: ThemeTokens) {
  const root = document.documentElement;
  for (const [token, value] of Object.entries(tokens)) {
    root.style.setProperty(`--${token}`, value);
  }
}
