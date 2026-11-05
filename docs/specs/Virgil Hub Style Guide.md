# Virgil Hub — Tactile Paper Design System

> **Superseded by [Paper & Key](Paper%20and%20Key.md)** (Nov 4, 2026). Kept for the reasoning; the values and code paths below are out of date.
### v0.1 · Direction capture · Oct 18, 2026

> **Aesthetic intent:** a personal hub that feels like objects on a desk. Warm paper cards that lift off the surface, wells and trays that sink into it, serif headings with a quiet sans for everything you scan. Calm, readable, a little physical. Replaces Industrial Glass (Athena v2) for the personal side of Virgil; the ops console screens can keep the opaque "console" palette.

Source designs: *Virgil Console* canvas, row 4 — **Hub — tactile card study**, **Hub — home**, **Hub — note**. Shell is **Layout E (navigator sidebar)** from row 3.

**In code:** `frontend/app/themes.ts` (the `light` and `dark` themes) and `frontend/app/tokens/*.css` (the defaults, which follow the OS light/dark setting). Token names in code differ from the tables below: `card` → `surface-card`, `card-hi` → `surface-raised`, `well` → `surface-well`, `well-deep` → `surface-sunk`, `tray` → `surface-tray`, and every shadow is prefixed `shadow-` (`--key` the shadow is `--shadow-key`).

---

## Design principles

**Material: paper and wells.** Two depths only. A surface is either *raised* (lit top edge plus a soft drop shadow) or *sunk* (a dark inner shadow from the top plus a light bottom lip). Never blur, never glass, never gradients across a surface.

**Depth carries grouping, not borders.** Cards don't get outlines. Hierarchy comes from what's raised, what's sunk, and the type. A sunk well inside a raised card is the standard container for lists: tasks, agenda, properties, code.

**Serif for voice, sans for work.** Headings, note titles, dates and greetings use the serif. Anything you read quickly — rows, labels, buttons, body copy in UI — is sans. Times, tags, paths and IDs are mono.

**Physical controls.** Primary buttons look like keys: a solid fill, a lit top edge and a hard 2px bottom edge. Checkboxes are sunk when empty and become a filled key when done. Selected rows are raised out of the list.

**One accent, used for links and "now".** The accent marks `[[wiki links]]`, today in the calendar, the current-time line, the focused event and checked boxes. Everything else is ink on paper.

---

## Typography

Three families.

| Role | Family | Weight | Size / tracking | Use |
|---|---|---|---|---|
| Display | Newsreader | 400 | 46–52px · −0.02em · lh 1.05 | Greeting, note title, page title |
| Card heading | Newsreader | 500 | 22–28px | Card titles (“Today”, “Tasks”, “October”) |
| Note H2 | Newsreader | 500 | 26px | Headings inside notes |
| Body (notes) | Geist | 400 | 16px · lh 1.75 | Note content, daily note |
| UI | Geist | 400/500 | 14–15px | Nav, rows, buttons, inputs |
| Caption | Geist | 400 | 12–13px | Secondary lines, counts |
| Mono | JetBrains Mono | 400 | 11–12px | Times, tags, file paths, kbd hints |
| Eyebrow | JetBrains Mono | 400 | 12px · 0.06–0.08em · UPPERCASE | “SUNDAY · OCTOBER 18 · 6:12 PM” |

In code all three are self-hosted by `next/font` in `layout.tsx` and read through `--font-display`, `--font-body` and `--font-mono`.

---

## Color tokens

### Light — paper (default)

| Token | Value | Use |
|---|---|---|
| `--desk` | `#E8E5DD` | Page ground (sidebar sits directly on it) |
| `--card` | `#F8F6F1` | Raised cards |
| `--card-hi` | `#FAF8F4` | Raised rows, notes and events inside wells |
| `--well` | `#ECE9E1` | Wells inside cards |
| `--well-deep` | `#DFDBD2` | Wells sitting on the desk (search, ask bar) |
| `--tray` | `#E2DED4` | Pressed-tray cards (variant C) |
| `--line` | `rgba(40,32,20,0.1)` | Hour lines, property dividers |
| `--ink-1` | `#1C1B19` | Primary text |
| `--ink-2` | `#2E2C28` | Note body |
| `--ink-3` | `#3E3B35` | Nav labels |
| `--ink-4` | `#55524B` | Secondary text |
| `--ink-5` | `#6B675E` | Captions, mono metadata (≥ 4.5:1 on card and well) |
| `--ink-done` | `#8A867C` | Completed tasks, past days. **Below 4.5:1**, so only for crossed-out or past items; use `--ink-5` if it has to be read |
| `--key` | `#23211E` | Primary button and “While you were out” card |
| `--key-edge` | `#0E0D0C` | Key bottom edge |
| `--on-key` | `#F8F6F1` | Text on key |
| `--accent` | `#3557C9` | Ink blue (alternates: clay `#B4583A`, sage `#4F7A55`, plum `#7A4F8F`) |
| `--accent-soft` | accent at 33% alpha | Wiki-link underline |
| `--ok` | `#1F8C50` | Status dot |

### Dark — charcoal

Same structure; the shadows flip from warm brown to black. The key inverts: in dark mode the primary button is paper on charcoal.

| Token | Charcoal | Ink (alt ground) |
|---|---|---|
| `--desk` | `#141311` | `#0E1117` |
| `--card` | `#1D1B19` | `#181C23` |
| `--card-hi` | `#2A2824` | `#20252E` |
| `--well` | `#181715` | `#12151B` |
| `--well-deep` | `#100F0E` | `#0B0D12` |
| `--tray` | `#171614` | `#111419` |
| `--line` | `rgba(255,255,255,0.07)` | `#262C36` |
| `--ink-1` | `#EEEAE2` | `#E8ECF2` |
| `--ink-2` | `#D6D1C6` | `#CBD2DC` |
| `--ink-3` | `#BDB8AC` | `#AEB6C2` |
| `--ink-4` | `#A29D92` | `#939BA8` |
| `--ink-5` | `#8F8A80` | `#838B98` |
| `--ink-done` | `#6E6A62` | `#5E6570` |
| `--key` | `#EEEAE2` | `#E8ECF2` |
| `--key-edge` | `rgba(0,0,0,0.6)` | `rgba(0,0,0,0.6)` |
| `--on-key` | `#1C1B19` | `#10131A` |
| `--accent` | `#8FA8FF` | `#8FA8FF` |
| `--ok` | `#5BC48A` | `#5BC48A` |

---

## Elevation (shadows)

The heart of the look. Every surface uses exactly one of these.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--raise` | `inset 0 1px 0 #FFF, inset 0 -2px 0 rgba(40,32,20,.05), 0 1px 2px rgba(40,32,20,.08), 0 14px 32px -12px rgba(40,32,20,.28)` | `inset 0 1px 0 rgba(255,255,255,.07), inset 0 -2px 0 rgba(0,0,0,.25), 0 1px 2px rgba(0,0,0,.5), 0 16px 34px -12px rgba(0,0,0,.7)` | Cards |
| `--raise-sm` | `inset 0 1px 0 #FFF, 0 1px 2px rgba(40,32,20,.12)` | `inset 0 1px 0 rgba(255,255,255,.06), 0 1px 2px rgba(0,0,0,.5)` | Rows in wells, active nav row, chips |
| `--lift` | `inset 0 1px 0 #FFF, 0 1px 1px rgba(40,32,20,.10), 0 6px 14px -8px rgba(40,32,20,.35)` | `inset 0 1px 0 rgba(255,255,255,.07), 0 1px 1px rgba(0,0,0,.5), 0 8px 16px -8px rgba(0,0,0,.7)` | Notes and events resting in a tray or well |
| `--sink` | `inset 0 2px 5px rgba(40,32,20,.16), inset 0 -1px 0 rgba(255,255,255,.9)` | `inset 0 2px 6px rgba(0,0,0,.55), inset 0 -1px 0 rgba(255,255,255,.05)` | Wells, inputs, empty checkboxes |
| `--press` | `inset 0 3px 8px rgba(40,32,20,.22), inset 0 -1px 0 rgba(255,255,255,.7)` | `inset 0 3px 9px rgba(0,0,0,.6), inset 0 -1px 0 rgba(255,255,255,.05)` | Pressed-tray cards |
| `--key` | `inset 0 1px 0 rgba(255,255,255,.18), 0 2px 0 var(--key-edge)` | `inset 0 1px 0 #FFF, 0 2px 0 var(--key-edge)` | Primary buttons, logo tile |
| `--key-accent` | `inset 0 1px 0 rgba(255,255,255,.25), 0 2px 0 rgba(0,0,0,.18)` | same | Today cell, checked box, focus event |

---

## Radius

| Element | Radius |
|---|---|
| Card (large note) | 28px |
| Card | 24px |
| Side-column card | 24px |
| Well inside card, ask bar | 18px |
| Note in tray | 16px |
| Buttons, search | 13–14px |
| Rows, events, calendar cells | 11–12px |
| Small keys (month arrows) | 11px |
| Chips / tags, checkbox | 6–8px |
| Status dot, avatar | full |

All spacing is in multiples of 2px; card padding is 22–28px, gaps between cards 22px.

---

## Layout — navigator shell (Layout E)

- **Sidebar** (256px, flat on `--desk`, 1px `--edge` on its right, per the canvas's "★ Baseline · Paper & Key"): wordmark → Home and New chat → conversation list → raised account card. One raised key slides to the active link; links have no fill of their own. Topic groups join the list once topics exist.
- **Main** sits directly on the desk. Header: mono eyebrow + serif display + ask bar (sunk). Below: a two-column grid of cards, `repeat(auto-fit, minmax(340px, 1fr))`, 22px gap.
- On narrow screens the sidebar stacks above main; the grid collapses to one column.

---

## Components

**Card.** `--card`, `--raise`, radius 26, padding 22–28. Header row = serif title left, caption or mono link right.

**Well.** `--well`, `--sink`, radius 18, padding 8. Holds rows. Never put a well directly on another well.

**Task row.** A `<button>` inside a well, min-height 44. Open: `--card-hi` + `--raise-sm`, ink-1. Done: transparent, no shadow, `--ink-done`, line-through. Checkbox 20×20: sunk when empty, accent + `--key-accent` with a white check when done. Mono tag on the right.

**Agenda.** A tall well with mono hour labels and 1px `--line` rules at 36px per hour. Past events are flat (`--tray`, ink-5); upcoming ones are raised (`--card-hi` + `--lift`); a focus block is filled with the accent. The current time is a 2px accent line with a dot.

**Month calendar.** 7-column grid with mono weekday initials. Days are 40px tall, radius 11. Past days `--ink-done`, today = accent fill + `--key-accent`, a 4px dot under days with events.

**Daily note.** A card with the serif title, mono file path as a link, body at 16/1.75, `[[wiki links]]` in the accent with a 1px `--accent-soft` underline, and sunk mono tag chips.

**Properties block.** A well laid out as a 110px / 1fr grid. Key in ink-5, value in ink-2; status values in the accent.

**Code block.** A well (`--sink`), radius 14, mono 13/1.7.

**Primary button (key).** `--key` fill, `--on-key` text, `--key` shadow, radius 13–14, height 44. At most one or two per screen.

**Secondary button.** `--card` fill, `--raise-sm` plus a soft drop, same size.

**“From Virgil” card.** A key-colored card (`--key` fill, serif title at 400) for Virgil's own output: overnight work, suggested actions. In dark mode it inverts to a paper card.

**Local graph.** A small SVG inside a well: the current note in the accent, neighbors as paper dots with a muted stroke, labels in 10px sans.

---

## Do / don't

**Do**
- Pick a depth for every surface: raised, sunk or pressed.
- Put lists in a well inside a card.
- Use the serif for anything with a “voice” (greetings, titles, dates); sans for everything else.
- Keep the accent for links, today/now and checked state.
- Use real `<button>` / `<input>` elements; hit areas ≥ 44px.

**Don't**
- Add borders to cards — depth replaces them.
- Stack wells or raise a card inside a raised card (use a well in between).
- Use the serif for buttons, nav or small labels.
- Use gradients, blur or glow.
- Use `--ink-done` for anything that has to be read.

---

*Virgil Hub · Tactile Paper · v0.1 · Newsreader + Geist + JetBrains Mono*
