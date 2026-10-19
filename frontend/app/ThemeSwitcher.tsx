"use client";

import { useEffect, useRef, useState } from "react";

import { Menu, MenuContent, MenuRadioGroup, MenuRadioItem, MenuTrigger } from "./Menu";
import { themes, type ThemeName, type ThemeTokens } from "./themes";

// Theme picker on the sidebar foot. "system" clears overrides so the CSS defaults
// (which follow the OS setting) show; otherwise the chosen theme's tokens are set
// on <html>. The choice is remembered per browser.
const STORAGE_KEY = "virgil-theme";
type Choice = ThemeName | "system";
const CHOICES: { value: Choice; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export default function ThemeSwitcher({ model }: { model?: string }) {
  const footRef = useRef<HTMLDivElement>(null);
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
    <div ref={footRef} className="sb-foot">
      <span className={model ? "sb-dot ok" : "sb-dot"} />
      homelab
      {model && (
        <span className="sb-model" title={model}>
          {model}
        </span>
      )}

      <Menu>
        <MenuTrigger className="sb-foot-more" aria-label="Theme">
          ⋮
        </MenuTrigger>
        {/* Above the foot, right edges lined up. */}
        <MenuContent anchor={footRef} side="top" align="end" sideOffset={4}>
          <MenuRadioGroup value={theme} onValueChange={(value) => choose(value as Choice)}>
            {CHOICES.map(({ value, label }) => (
              <MenuRadioItem key={value} value={value}>
                {label}
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
        </MenuContent>
      </Menu>
    </div>
  );
}

function read(): Choice | undefined {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved && CHOICES.some((c) => c.value === saved) ? (saved as Choice) : undefined;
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
