"use client";

import { useLayoutEffect, useRef, useState } from "react";

import { Menu, MenuContent, MenuRadioGroup, MenuRadioItem, MenuTrigger } from "./Menu";
import { THEME_STORAGE_KEY as STORAGE_KEY, themes, type ThemeName } from "./themes";

// Theme picker on the sidebar foot. "system" clears overrides so the CSS defaults
// (which follow the OS setting) show; otherwise the chosen theme's tokens are set
// on <html>. The choice is remembered per browser; themeScript (layout.tsx) applies
// it on load, before first paint.
type Choice = ThemeName | "system";
const CHOICES: { value: Choice; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export default function ThemeSwitcher({ model }: { model?: string }) {
  const footRef = useRef<HTMLDivElement>(null);
  const [theme, setTheme] = useState<Choice>("system");

  // localStorage only exists in the browser, so the saved choice is read after
  // mount. themeScript already applied it; applying again covers development,
  // where Strict Mode's remount clears the inline styles on <html>. A layout
  // effect, so that happens before paint.
  useLayoutEffect(() => {
    const saved = read();
    if (!saved) return;
    setTheme(saved);
    apply(saved);
  }, []);

  function choose(name: Choice) {
    setTheme(name);
    apply(name);
    try {
      localStorage.setItem(STORAGE_KEY, name);
    } catch {
      // Storage blocked (private window); the switch still works for this page load.
    }
  }

  return (
    <>
      <div className="sb-status">
        <span className={model ? "sb-dot ok" : "sb-dot"} />
        {model ? "Model ready" : "No model loaded"}
      </div>
      <div ref={footRef} className="sb-foot">
        <span className="sb-avatar" aria-hidden="true">
          H
        </span>
        <span className="sb-foot-text">
          homelab
          {model && (
            <span className="sb-model" title={model}>
              {model}
            </span>
          )}
        </span>

        <Menu>
          <MenuTrigger className="sb-foot-more" aria-label="Theme">
            <svg width="16" height="16" viewBox="0 0 24 24" className="sb-icon" aria-hidden="true">
              <path d="M12 4V2M12 22v-2M4 12H2M22 12h-2M5.6 5.6L4.2 4.2M19.8 19.8l-1.4-1.4M5.6 18.4l-1.4 1.4M19.8 4.2l-1.4 1.4M12 7a5 5 0 110 10 5 5 0 010-10z" />
            </svg>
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
    </>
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

// Inline vars on <html> beat the :root rules in tokens/*.css. For "system", they're
// removed so the CSS defaults show again.
function apply(name: Choice) {
  const root = document.documentElement;
  const tokens = name === "system" ? undefined : themes[name];
  for (const token of Object.keys(themes.light) as (keyof typeof themes.light)[]) {
    if (tokens) root.style.setProperty(`--${token}`, tokens[token]);
    else root.style.removeProperty(`--${token}`);
  }
  // Native controls and scrollbars follow the theme too.
  if (name === "system") root.style.removeProperty("color-scheme");
  else root.style.setProperty("color-scheme", name);
}
