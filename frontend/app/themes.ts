// Themes live in tokens.css as data-theme="dark" (the default) and "light". The saved
// appearance is applied before first paint by themeScript; Appearance.tsx owns it after.

export type ThemeName = "light" | "dark";
export type ThemeChoice = ThemeName | "system"; // unset is the same as "system"

export type SavedAppearance = {
  background?: string; // an id from backgrounds.ts, or "none"
  artOpacity?: Partial<Record<ThemeName, number>>; // 0–100, per theme
  sidebarFill?: number; // 0–100
  cardFill?: number; // 0–100
  moving?: boolean;
  sidebarCollapsed?: boolean;
};

// localStorage keys.
export const THEME_STORAGE_KEY = "virgil-theme";
export const APPEARANCE_STORAGE_KEY = "virgil-appearance";

// Inlined in <head> by layout.tsx. Runs while the HTML is parsed, so nothing flashes
// while React loads.
export const themeScript = `(function(){try{var r=document.documentElement,n=localStorage.getItem(${JSON.stringify(THEME_STORAGE_KEY)});if(n!=="light"&&n!=="dark")n=matchMedia("(prefers-color-scheme: light)").matches?"light":"dark";r.dataset.theme=n;var a=JSON.parse(localStorage.getItem(${JSON.stringify(APPEARANCE_STORAGE_KEY)})||"{}"),o=a.artOpacity&&a.artOpacity[n];if(o!=null)r.style.setProperty("--art-opacity",o/100);if(a.sidebarFill!=null)r.style.setProperty("--sidebar-fill",a.sidebarFill/100);if(a.cardFill!=null)r.style.setProperty("--card-fill",a.cardFill/100);if(a.sidebarCollapsed)r.dataset.sidebar="collapsed"}catch(e){}})()`;
