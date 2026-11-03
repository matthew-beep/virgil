// Themes: tactile paper (light) and charcoal (dark).
// Each theme fills the same token names that tokens/*.css define, so components keep
// reading var(--ink-5), var(--shadow-raise) etc. and never know which theme is on.
// The CSS files stay the default (first paint; they follow the OS light/dark setting);
// ThemeSwitcher.tsx overrides them when a theme is chosen. Keep the two in step.
//
// Themes are full "skins": color plus elevation (shadows), shape (card border and
// radii) and type (fonts), because this look is made of depth, not color.
// See "docs/specs/Virgil Hub Style Guide.md" for where each token is used.
//
// Conventions
// - "ink-1" is the highest-contrast text, "ink-5" the quietest readable one
//   (>= 4.5:1 on surface-card). "ink-done" is for crossed-out / past items only.
// - No card borders. A surface is raised (shadow-raise), sunk (shadow-sink) or
//   pressed (shadow-press).
// - "key" is the primary-button fill: dark on light, paper on dark.

export type ThemeTokens = {
  // Ground
  desk: string;
  "desk-wash": string;

  // Surfaces
  "surface-card": string; // cards
  "surface-raised": string; // rows/notes/events raised inside a card or well
  "surface-well": string; // wells inside a card (lists, agenda, code)
  "surface-sunk": string; // wells sitting on the desk (search, ask bar)
  "surface-tray": string; // pressed-tray cards
  "surface-tile": string; // outline tiles on a card
  "surface-sel": string; // hovered rows
  "surface-scrim": string; // modal backdrop

  // Hairlines
  "line-faint": string;
  line: string;
  "line-strong": string;
  "line-hover": string;
  edge: string; // the sidebar's right edge
  scrollbar: string;

  // Ink ramp, highest contrast first
  "ink-1": string;
  "ink-2": string;
  "ink-3": string;
  "ink-4": string;
  "ink-5": string;
  "ink-done": string;
  "ink-on-accent": string;

  // Primary button ("key")
  key: string;
  "key-edge": string;
  "on-key": string;

  // Accent
  accent: string;
  "accent-fg": string;
  "accent-line": string;
  "accent-fill": string;

  // Semantic
  ok: string;
  "ok-fg": string;
  "ok-fill": string;
  "ok-line": string;
  danger: string;
  "danger-fg": string;
  "danger-fill": string;
  "danger-line": string;

  // Elevation (box-shadow values)
  "shadow-raise": string; // cards
  "shadow-raise-sm": string; // rows in wells, chips
  "shadow-nav-key": string; // the sidebar's sliding key, the account card
  "shadow-lift": string; // notes/events resting in a tray or well, popovers
  "shadow-sink": string; // wells, inputs, empty checkboxes
  "shadow-press": string; // pressed trays
  "shadow-key": string; // primary buttons
  "shadow-key-accent": string; // today cell, checked box, accent-filled blocks

  // Shape
  "card-border": string; // border shorthand, or "none"
  "radius-card": string;
  "radius-control": string; // buttons, inputs, rows

  // Type. The --font-newsreader etc. variables come from next/font in layout.tsx.
  "font-display": string; // headings, titles, greeting
  "font-body": string; // UI and body copy
  "font-mono": string; // times, tags, paths, code
};

const shape = {
  "card-border": "none",
  "radius-card": "24px",
  "radius-control": "13px",
} as const;

const type = {
  "font-display": "var(--font-newsreader), Georgia, serif",
  "font-body": "var(--font-geist), system-ui, sans-serif",
  "font-mono": "var(--font-jetbrains), ui-monospace, Menlo, monospace",
} as const;

// Warm paper. Canvas row 4.
const light: ThemeTokens = {
  desk: "#E8E5DD",
  "desk-wash": "none",

  "surface-card": "#F8F6F1",
  "surface-raised": "#FAF8F4",
  "surface-well": "#ECE9E1",
  "surface-sunk": "#DFDBD2",
  "surface-tray": "#E2DED4",
  "surface-tile": "rgba(255, 255, 255, 0.4)",
  "surface-sel": "rgba(40, 32, 20, 0.07)",
  "surface-scrim": "rgba(28, 27, 25, 0.35)",

  "line-faint": "#E4E0D7",
  line: "rgba(40, 32, 20, 0.1)",
  "line-strong": "#D0CBC0",
  "line-hover": "#A8A296",
  edge: "rgba(40, 32, 20, 0.13)",
  scrollbar: "rgba(40, 32, 20, 0.2)",

  "ink-1": "#1C1B19",
  "ink-2": "#2E2C28",
  "ink-3": "#3E3B35",
  "ink-4": "#55524B",
  "ink-5": "#6B675E",
  "ink-done": "#8A867C", // below 4.5:1, so crossed-out / past items only
  "ink-on-accent": "#FFFFFF",

  key: "#23211E",
  "key-edge": "#0E0D0C",
  "on-key": "#F8F6F1",

  accent: "#3557C9", // alternates: clay #B4583A, sage #4F7A55, plum #7A4F8F
  "accent-fg": "#2E4DB5",
  "accent-line": "rgba(53, 87, 201, 0.33)",
  "accent-fill": "rgba(53, 87, 201, 0.10)",

  ok: "#1F8C50",
  "ok-fg": "#1F6E43",
  "ok-fill": "rgba(46, 139, 87, 0.12)",
  "ok-line": "rgba(46, 139, 87, 0.35)",
  danger: "#C2413A",
  "danger-fg": "#9E2F29",
  "danger-fill": "rgba(194, 65, 58, 0.10)",
  "danger-line": "rgba(194, 65, 58, 0.35)",

  "shadow-raise":
    "inset 0 1px 0 #FFFFFF, 0 1px 2px rgba(40,32,20,0.08), 0 16px 36px -14px rgba(40,32,20,0.3)",
  "shadow-raise-sm": "inset 0 1px 0 #FFFFFF, 0 1px 2px rgba(40,32,20,0.12)",
  "shadow-nav-key": "inset 0 1px 0 #FFFFFF, 0 1px 2px rgba(40,32,20,0.12), 0 8px 18px -12px rgba(40,32,20,0.22)",
  "shadow-lift":
    "inset 0 1px 0 #FFFFFF, 0 1px 1px rgba(40,32,20,0.10), 0 6px 14px -8px rgba(40,32,20,0.35)",
  "shadow-sink": "inset 0 2px 5px rgba(40,32,20,0.16), inset 0 -1px 0 rgba(255,255,255,0.9)",
  "shadow-press": "inset 0 3px 8px rgba(40,32,20,0.22), inset 0 -1px 0 rgba(255,255,255,0.7)",
  "shadow-key": "inset 0 1px 0 rgba(255,255,255,0.18), 0 2px 0 #0E0D0C, 0 6px 14px -6px rgba(0,0,0,0.45)",
  "shadow-key-accent": "inset 0 1px 0 rgba(255,255,255,0.25), 0 2px 0 rgba(0,0,0,0.18)",

  ...shape,
  ...type,
};

// Warm charcoal. Canvas row 5. The key inverts to paper; the accent is lifted
// so it stays readable, and text on it is dark.
const dark: ThemeTokens = {
  desk: "#141311",
  "desk-wash": "none",

  "surface-card": "#1D1B19",
  "surface-raised": "#2A2824",
  "surface-well": "#181715",
  "surface-sunk": "#100F0E",
  "surface-tray": "#171614",
  "surface-tile": "rgba(255, 255, 255, 0.025)",
  "surface-sel": "rgba(255, 255, 255, 0.065)",
  "surface-scrim": "rgba(0, 0, 0, 0.6)",

  "line-faint": "#252320",
  line: "rgba(255, 255, 255, 0.07)",
  "line-strong": "#3A3632",
  "line-hover": "#5A554D",
  edge: "rgba(255, 255, 255, 0.09)",
  scrollbar: "rgba(255, 255, 255, 0.13)",

  "ink-1": "#EEEAE2",
  "ink-2": "#D6D1C6",
  "ink-3": "#BDB8AC",
  "ink-4": "#A29D92",
  "ink-5": "#8F8A80",
  "ink-done": "#6E6A62", // crossed-out / past items only
  "ink-on-accent": "#10131A",

  key: "#EEEAE2",
  "key-edge": "rgba(0, 0, 0, 0.6)",
  "on-key": "#1C1B19",

  accent: "#8FA8FF", // alternates: clay #E08A6A, sage #8DBF93, plum #C39BD6
  "accent-fg": "#A9BCFF",
  "accent-line": "rgba(143, 168, 255, 0.4)",
  "accent-fill": "rgba(143, 168, 255, 0.12)",

  ok: "#5BC48A",
  "ok-fg": "#8ADBAE",
  "ok-fill": "rgba(91, 196, 138, 0.12)",
  "ok-line": "rgba(91, 196, 138, 0.4)",
  danger: "#F07A6E",
  "danger-fg": "#F7A79E",
  "danger-fill": "rgba(240, 122, 110, 0.12)",
  "danger-line": "rgba(240, 122, 110, 0.4)",

  "shadow-raise":
    "inset 0 1px 0 rgba(255,255,255,0.05), 0 1px 2px rgba(0,0,0,0.5), 0 18px 40px -16px rgba(0,0,0,0.7)",
  "shadow-raise-sm": "inset 0 1px 0 rgba(255,255,255,0.06), 0 1px 2px rgba(0,0,0,0.5)",
  "shadow-nav-key": "inset 0 1px 0 rgba(255,255,255,0.06), 0 1px 2px rgba(0,0,0,0.5), 0 8px 18px -12px rgba(0,0,0,0.5)",
  "shadow-lift":
    "inset 0 1px 0 rgba(255,255,255,0.07), 0 1px 1px rgba(0,0,0,0.5), 0 8px 16px -8px rgba(0,0,0,0.7)",
  "shadow-sink": "inset 0 2px 6px rgba(0,0,0,0.55), inset 0 -1px 0 rgba(255,255,255,0.05)",
  "shadow-press": "inset 0 3px 9px rgba(0,0,0,0.6), inset 0 -1px 0 rgba(255,255,255,0.05)",
  "shadow-key": "inset 0 1px 0 #FFFFFF, 0 2px 0 rgba(0,0,0,0.6), 0 6px 14px -6px rgba(0,0,0,0.45)",
  "shadow-key-accent": "inset 0 1px 0 rgba(255,255,255,0.3), 0 2px 0 rgba(0,0,0,0.4)",

  ...shape,
  ...type,
};

export const themes = { light, dark } satisfies Record<string, ThemeTokens>;

export type ThemeName = keyof typeof themes;

// localStorage key for the choice: "light", "dark" or "system" (or unset).
export const THEME_STORAGE_KEY = "virgil-theme";

// Inlined in <head> by layout.tsx. Runs while the HTML is parsed, before the first
// paint, so a chosen theme doesn't flash the OS default while React loads. Does
// what ThemeSwitcher's apply() does; "system" or nothing saved leaves the CSS defaults.
export const themeScript = `(function(){try{var n=localStorage.getItem(${JSON.stringify(THEME_STORAGE_KEY)});var t=${JSON.stringify(themes)}[n];if(!t)return;var s=document.documentElement.style;for(var k in t)s.setProperty("--"+k,t[k]);s.setProperty("color-scheme",n)}catch(e){}})()`;
