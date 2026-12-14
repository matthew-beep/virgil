// Playground wrapper for lucide-react (bundled into public/playground-runtime/lucide-react.js).
//
// lucide-react v1 removed brand icons (Github, Linkedin, Twitter, ...) that models
// frequently import, and models also misspell or invent icon names (e.g. Githib,
// Refresh, Gear). With native ESM named imports, one missing icon crashes the
// whole preview. scripts/check-playground-build.mjs rewrites static lucide-react imports to read
// through this module's default Proxy so missing icons resolve to restored brand
// icons, aliases, close typos, or a neutral fallback instead of throwing.

import * as lucide from "lucide-react";
import { createLucideIcon } from "lucide-react";

export * from "lucide-react";

// Classic Lucide brand icons removed in lucide-react v1 (24x24 stroke paths).
const BRAND_NODES = {
  Chrome: [
    ["circle", { cx: "12", cy: "12", r: "10", key: "0" }],
    ["circle", { cx: "12", cy: "12", r: "4", key: "1" }],
    ["line", { x1: "21.17", x2: "12", y1: "8", y2: "8", key: "2" }],
    ["line", { x1: "3.95", x2: "8.54", y1: "6.06", y2: "14", key: "3" }],
    ["line", { x1: "10.88", x2: "15.46", y1: "21.94", y2: "14", key: "4" }],
  ],
  Codepen: [
    ["polygon", { points: "12 2 22 8.5 22 15.5 12 22 2 15.5 2 8.5 12 2", key: "0" }],
    ["line", { x1: "12", x2: "12", y1: "22", y2: "15.5", key: "1" }],
    ["polyline", { points: "22 8.5 12 15.5 2 8.5", key: "2" }],
    ["polyline", { points: "2 15.5 12 8.5 22 15.5", key: "3" }],
    ["line", { x1: "12", x2: "12", y1: "2", y2: "8.5", key: "4" }],
  ],
  Codesandbox: [
    ["path", { d: "M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z", key: "0" }],
    ["polyline", { points: "7.5 4.21 12 6.81 16.5 4.21", key: "1" }],
    ["polyline", { points: "7.5 19.79 7.5 14.6 3 12", key: "2" }],
    ["polyline", { points: "21 12 16.5 14.6 16.5 19.79", key: "3" }],
    ["polyline", { points: "3.27 6.96 12 12.01 20.73 6.96", key: "4" }],
    ["line", { x1: "12", x2: "12", y1: "22.08", y2: "12", key: "5" }],
  ],
  Dribbble: [
    ["circle", { cx: "12", cy: "12", r: "10", key: "0" }],
    ["path", { d: "M19.13 5.09C15.22 9.14 10 10.44 2.25 10.94", key: "1" }],
    ["path", { d: "M21.75 12.84c-6.62-1.41-12.14 1-16.38 6.32", key: "2" }],
    ["path", { d: "M8.56 2.75c4.37 6 6 9.42 8 17.72", key: "3" }],
  ],
  Facebook: [
    ["path", { d: "M18 2h-3a5 5 0 0 0-5 5v3H7v4h3v8h4v-8h3l1-4h-4V7a1 1 0 0 1 1-1h3z", key: "0" }],
  ],
  Figma: [
    ["path", { d: "M5 5.5A3.5 3.5 0 0 1 8.5 2H12v7H8.5A3.5 3.5 0 0 1 5 5.5z", key: "0" }],
    ["path", { d: "M12 2h3.5a3.5 3.5 0 1 1 0 7H12V2z", key: "1" }],
    ["path", { d: "M12 12.5a3.5 3.5 0 1 1 7 0 3.5 3.5 0 1 1-7 0z", key: "2" }],
    ["path", { d: "M5 19.5A3.5 3.5 0 0 1 8.5 16H12v3.5a3.5 3.5 0 1 1-7 0z", key: "3" }],
    ["path", { d: "M5 12.5A3.5 3.5 0 0 1 8.5 9H12v7H8.5A3.5 3.5 0 0 1 5 12.5z", key: "4" }],
  ],
  Framer: [
    ["path", { d: "M5 16V9h14V2H5l14 14h-7m-7 0 7 7v-7m-7 0h7", key: "0" }],
  ],
  Github: [
    ["path", { d: "M15 22v-4a4.8 4.8 0 0 0-1-3.5c3 0 6-2 6-5.5.08-1.25-.27-2.48-1-3.5.28-1.15.28-2.35 0-3.5 0 0-1 0-3 1.5-2.64-.5-5.36-.5-8 0C6 2 5 2 5 2c-.3 1.15-.3 2.35 0 3.5A5.403 5.403 0 0 0 4 9c0 3.5 3 5.5 6 5.5-.39.49-.68 1.05-.85 1.65-.17.6-.22 1.23-.15 1.85v4", key: "0" }],
    ["path", { d: "M9 18c-4.51 2-5-2-7-2", key: "1" }],
  ],
  Gitlab: [
    ["path", { d: "m22 13.29-3.33-10a.42.42 0 0 0-.14-.18.38.38 0 0 0-.22-.11.39.39 0 0 0-.23.07.42.42 0 0 0-.14.18l-2.26 6.67H8.32L6.1 3.26a.42.42 0 0 0-.1-.18.38.38 0 0 0-.26-.08.39.39 0 0 0-.23.07.42.42 0 0 0-.14.18L2 13.29a.74.74 0 0 0 .27.83L12 21l9.69-6.88a.71.71 0 0 0 .31-.83Z", key: "0" }],
  ],
  Instagram: [
    ["rect", { width: "20", height: "20", x: "2", y: "2", rx: "5", ry: "5", key: "0" }],
    ["path", { d: "M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z", key: "1" }],
    ["line", { x1: "17.5", x2: "17.51", y1: "6.5", y2: "6.5", key: "2" }],
  ],
  Linkedin: [
    ["path", { d: "M16 8a6 6 0 0 1 6 6v7h-4v-7a2 2 0 0 0-2-2 2 2 0 0 0-2 2v7h-4v-7a6 6 0 0 1 6-6z", key: "0" }],
    ["rect", { width: "4", height: "12", x: "2", y: "9", key: "1" }],
    ["circle", { cx: "4", cy: "4", r: "2", key: "2" }],
  ],
  Pocket: [
    ["path", { d: "M4 3h16a2 2 0 0 1 2 2v6a10 10 0 0 1-10 10A10 10 0 0 1 2 11V5a2 2 0 0 1 2-2z", key: "0" }],
    ["polyline", { points: "8 10 12 14 16 10", key: "1" }],
  ],
  Slack: [
    ["rect", { width: "3", height: "8", x: "13", y: "2", rx: "1.5", key: "0" }],
    ["path", { d: "M19 8.5V10h1.5A1.5 1.5 0 1 0 19 8.5", key: "1" }],
    ["rect", { width: "3", height: "8", x: "8", y: "14", rx: "1.5", key: "2" }],
    ["path", { d: "M5 15.5V14H3.5A1.5 1.5 0 1 0 5 15.5", key: "3" }],
    ["rect", { width: "8", height: "3", x: "14", y: "13", rx: "1.5", key: "4" }],
    ["path", { d: "M15.5 19H14v1.5a1.5 1.5 0 1 0 1.5-1.5", key: "5" }],
    ["rect", { width: "8", height: "3", x: "2", y: "8", rx: "1.5", key: "6" }],
    ["path", { d: "M8.5 5H10V3.5A1.5 1.5 0 1 0 8.5 5", key: "7" }],
  ],
  Trello: [
    ["rect", { width: "18", height: "18", x: "3", y: "3", rx: "2", ry: "2", key: "0" }],
    ["rect", { width: "3", height: "9", x: "7", y: "7", key: "1" }],
    ["rect", { width: "3", height: "5", x: "14", y: "7", key: "2" }],
  ],
  Twitch: [
    ["path", { d: "M21 2H3v16h5v4l4-4h5l4-4V2zm-10 9V7m5 4V7", key: "0" }],
  ],
  Twitter: [
    ["path", { d: "M22 4s-.7 2.1-2 3.4c1.6 10-9.4 17.3-18 11.6 2.2.1 4.4-.6 6-2C3 15.5.5 9.6 3 5c2.2 2.6 5.6 4.1 9 4-.9-4.2 4-6.6 7-3.8 1.1 0 3-1.2 3-1.2z", key: "0" }],
  ],
  Youtube: [
    ["path", { d: "M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17", key: "0" }],
    ["path", { d: "m10 15 5-3-5-3z", key: "1" }],
  ],
};

const brandIcons = Object.fromEntries(
  Object.entries(BRAND_NODES).map(([name, node]) => [name, createLucideIcon(name, node)]),
);

export const {
  Chrome,
  Codepen,
  Codesandbox,
  Dribbble,
  Facebook,
  Figma,
  Framer,
  Github,
  Gitlab,
  Instagram,
  Linkedin,
  Pocket,
  Slack,
  Trello,
  Twitch,
  Twitter,
  Youtube,
} = brandIcons;

// Common names models invent or borrow from Heroicons/Material.
const ALIASES = {
  adjustments: "SlidersHorizontal",
  arrowpath: "RefreshCw",
  back: "ArrowLeft",
  bars3: "Menu",
  bellalert: "BellRing",
  calendardays: "Calendar",
  chat: "MessageSquare",
  chatbubbleleft: "MessageCircle",
  checkmark: "Check",
  chevrondoubleleft: "ChevronsLeft",
  chevrondoubleright: "ChevronsRight",
  close: "X",
  cog6tooth: "Settings",
  cog8tooth: "Settings",
  dashboard: "LayoutDashboard",
  discord: "MessageCircle",
  documenttext: "FileText",
  dotshorizontal: "MoreHorizontal",
  dotsvertical: "MoreVertical",
  email: "Mail",
  envelope: "Mail",
  error: "AlertCircle",
  exclamationcircle: "AlertCircle",
  exclamationtriangle: "AlertTriangle",
  fire: "Flame",
  forward: "ArrowRight",
  gear: "Settings",
  hamburger: "Menu",
  informationcircle: "Info",
  lightning: "Zap",
  lockclosed: "Lock",
  login: "LogIn",
  logout: "LogOut",
  magnifyingglass: "Search",
  paperairplane: "Send",
  paperplane: "Send",
  pencilsquare: "SquarePen",
  photograph: "Image",
  profile: "User",
  questionmarkcircle: "HelpCircle",
  refresh: "RefreshCw",
  spinner: "Loader2",
  stopwatch: "Timer",
  success: "CircleCheck",
  trashcan: "Trash2",
  volumedown: "Volume1",
  volumeoff: "VolumeX",
  volumeup: "Volume2",
  warning: "AlertTriangle",
  xmark: "X",
};

const FallbackIcon = createLucideIcon("circle-dot", [
  ["circle", { cx: "12", cy: "12", r: "10", key: "0" }],
  ["circle", { cx: "12", cy: "12", r: "1", key: "1" }],
]);

const SKIP_KEYS = new Set(["createLucideIcon", "icons", "useLucideContext", "LucideProvider", "default"]);

// All direct exports in one plain object so exact hits are O(1).
const direct = Object.assign(Object.create(null), lucide, brandIcons);

let byLower = null;
const missCache = new Map();

function getByLower() {
  if (byLower) return byLower;
  byLower = new Map();
  // Prefer canonical names (lucide.icons + brandIcons) first, then aliases.
  for (const [k, v] of Object.entries(brandIcons)) byLower.set(k.toLowerCase(), v);
  if (lucide.icons) {
    for (const [k, v] of Object.entries(lucide.icons)) {
      const low = k.toLowerCase();
      if (!byLower.has(low)) byLower.set(low, v);
    }
  }
  for (const [k, v] of Object.entries(lucide)) {
    if (SKIP_KEYS.has(k)) continue;
    const low = k.toLowerCase();
    if (!byLower.has(low)) byLower.set(low, v);
  }
  return byLower;
}

function normalize(name) {
  let n = name;
  if (n.length > 6 && n.startsWith("Lucide")) n = n.slice(6);
  if (n.length > 4 && n.endsWith("Icon")) n = n.slice(0, -4);
  return n.toLowerCase().replace(/[^a-z0-9]/g, "");
}

// One substitution, insertion, deletion, or adjacent transposition.
function isWithinOneEdit(a, b) {
  const la = a.length;
  const lb = b.length;
  if (Math.abs(la - lb) > 1) return false;
  let i = 0;
  let j = 0;
  while (i < la && j < lb && a[i] === b[j]) {
    i++;
    j++;
  }
  if (i === la && j === lb) return true;
  if (la === lb) {
    if (a.slice(i + 1) === b.slice(j + 1)) return true;
    return i + 1 < la && a[i] === b[j + 1] && a[i + 1] === b[j] && a.slice(i + 2) === b.slice(j + 2);
  }
  return la > lb ? a.slice(i + 1) === b.slice(j) : a.slice(i) === b.slice(j + 1);
}

function resolveIcon(name) {
  if (name in direct) return direct[name];
  if (missCache.has(name)) return missCache.get(name);

  const map = getByLower();
  const norm = normalize(name);
  let found = map.get(name.toLowerCase()) ?? map.get(norm);

  if (!found && norm in ALIASES) {
    found = direct[ALIASES[norm]];
  }

  if (!found && norm.length >= 5) {
    for (const [k, v] of map) {
      if (isWithinOneEdit(norm, k)) {
        found = v;
        break;
      }
    }
  }

  const resolved = found ?? FallbackIcon;
  missCache.set(name, resolved);
  return resolved;
}

function makeProxy(target) {
  return new Proxy(target, {
    get(obj, prop) {
      if (typeof prop !== "string" || prop === "then" || prop === "__esModule" || prop === "default") {
        return obj[prop];
      }
      if (prop === "icons") return iconsProxy;
      return resolveIcon(prop);
    },
  });
}

const iconsProxy = makeProxy(Object.assign(Object.create(null), lucide.icons, brandIcons));
const lucideProxy = makeProxy(direct);

export default lucideProxy;
