// Color themes. Each theme fills the same token names that tokens/colors.css defines,
// so components keep reading var(--ink-5) etc. and never know which theme is on.
// colors.css stays the default (first paint, production); ThemeSwitcher.tsx overrides it
// in dev. The semantic aliases (--surface-card, --text-muted, …) stay in colors.css since
// they only point at these.

export type ThemeTokens = {
  // Ground
  desk: string;
  "desk-wash": string;

  // Surfaces
  "glass-card": string;
  "glass-raised": string;
  "glass-well": string;
  "glass-scrim": string;

  // Hairlines
  "line-faint": string;
  line: string;
  "line-strong": string;
  "line-hover": string;

  // Ink ramp, brightest first
  "ink-1": string;
  "ink-2": string;
  "ink-3": string;
  "ink-4": string;
  "ink-5": string;
  "ink-on-accent": string;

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
};

// Current look, copied from tokens/colors.css. Keep the two in step.
const aurora: ThemeTokens = {
  desk: "hsl(0 0% 3.5%)",
  "desk-wash": "radial-gradient(900px 520px at 92% 112%, hsl(205 40% 11%), transparent 62%)",

  "glass-card": "rgba(255, 255, 255, 0.05)",
  "glass-raised": "rgba(255, 255, 255, 0.07)",
  "glass-well": "rgba(255, 255, 255, 0.035)",
  "glass-scrim": "rgba(10, 10, 12, 0.55)",

  "line-faint": "rgba(255, 255, 255, 0.05)",
  line: "rgba(255, 255, 255, 0.07)",
  "line-strong": "rgba(255, 255, 255, 0.1)",
  "line-hover": "rgba(255, 255, 255, 0.24)",

  "ink-1": "hsl(0 0% 97%)",
  "ink-2": "hsl(0 0% 88%)",
  "ink-3": "hsl(0 0% 76%)",
  "ink-4": "hsl(0 0% 66%)",
  "ink-5": "hsl(0 0% 57%)",
  "ink-on-accent": "hsl(0 0% 4%)",

  accent: "hsl(210 100% 52%)",
  "accent-fg": "hsl(210 100% 70%)",
  "accent-line": "hsl(210 100% 52% / 0.5)",
  "accent-fill": "hsl(210 100% 52% / 0.13)",

  ok: "hsl(145 60% 48%)",
  "ok-fg": "hsl(145 50% 66%)",
  "ok-fill": "hsl(145 50% 40% / 0.14)",
  "ok-line": "hsl(145 35% 36% / 0.7)",
  danger: "hsl(0 60% 52%)",
  "danger-fg": "hsl(0 60% 70%)",
  "danger-fill": "hsl(0 55% 42% / 0.15)",
  "danger-line": "hsl(0 45% 46% / 0.6)",
};

// Opaque greys from the "Virgil Console" canvas (Main.dc.html). No glass, no wash.
const consoleTheme: ThemeTokens = {
  desk: "#070708",
  "desk-wash": "none",

  "glass-card": "#0D0D0F", // app shell card
  "glass-raised": "#131316", // VRAM card, search field
  "glass-well": "#111113", // stat strip, segmented control
  "glass-scrim": "rgba(7, 7, 8, 0.7)", // not on the canvas

  "line-faint": "#1A1A1E",
  line: "#1E1E22",
  "line-strong": "#2A2A30",
  "line-hover": "#4A4A52",

  "ink-1": "#F2F2F3",
  "ink-2": "#C9C9CE",
  "ink-3": "#A3A3AA",
  "ink-4": "#8E8E96",
  "ink-5": "#7E7E86",
  "ink-on-accent": "#0A0A0B",

  accent: "#4C8DFF",
  "accent-fg": "#7FB0FF",
  "accent-line": "#24406E",
  "accent-fill": "#111C30",

  ok: "#3DD68C",
  "ok-fg": "#7FE3B0", // not on the canvas
  "ok-fill": "rgba(61, 214, 140, 0.12)", // not on the canvas
  "ok-line": "rgba(61, 214, 140, 0.4)", // not on the canvas
  // The canvas has no red; these are placeholders.
  danger: "#E5484D",
  "danger-fg": "#FF8A8E",
  "danger-fill": "rgba(229, 72, 77, 0.14)",
  "danger-line": "rgba(229, 72, 77, 0.45)",
};

export const themes = { aurora, console: consoleTheme } satisfies Record<string, ThemeTokens>;

export type ThemeName = keyof typeof themes;

