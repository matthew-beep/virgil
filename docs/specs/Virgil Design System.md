# Virgil Design System

> **Superseded by [Paper & Key](Paper%20and%20Key.md)** (Nov 4, 2026). Kept for the reasoning; the values and code paths below are out of date.

Sep 28, 2026 · @Matthew Herradura

Reference for Virgil's visual language, written up from the Claude Design project ([Virgil Design System](https://claude.ai/design/p/85b16c9f-69a5-46f2-9fe2-1edf97f729a3?file=Virgil+Design+System.dc.html)). The direction is called **Aurora**: dark glass cards floating on a near-black desk. The design project is the source of truth for values (`tokens/*.css`, `components/core/`). This doc covers the reasoning behind them, where the sources disagree with each other, and how to bring the system into `frontend/`.

## The Idea in One Line

**The app is a set of glass cards on a dark desk, not a page.** No shell frame wraps the app. The header and footer sit directly on the desk with no background. The only real surfaces are floating cards (sidebar, content, panels) with 14px gaps between them. Every other rule follows from this.

## Principles

| Principle | Meaning |
|---|---|
| **Float, don't frame** | Sidebar and content are separate cards on the desk. There is no wrapper around the app. |
| **Glass only where you work** | Blur and translucency are only for app regions. Header and footer stay plain. |
| **One accent** | Blue marks the primary action, the current selection and what's in context. Nothing else is blue. |
| **Measure, then shed** | Layouts respond to the measured card width (`ResizeObserver`), not the viewport. Columns and secondary actions drop first. |

Voice and content rules come from the project readme and count as part of the system:

- **A tool, not a personality.** Virgil never says "I", rarely says "you", and never greets. No "Welcome back", no emoji anywhere.
- **Sentence case everywhere.** Uppercase only for the eyebrow above a view title (`KNOWLEDGE BASE / FILES`, `+0.2em`) and short column labels.
- **Exact numbers with units.** Write `42 results, 180 ms`, `avg 3.4 s`, `3,610 tok`. Never "a few seconds ago" or "~200ms".
- **The system narrates its work in lowercase fragments**, with no capital and no period: `indexing 12 new files`, `captioning page 1 of 6`, `aborted at 41% · disk quota`.
- **Empty and error states say what to do, not how it feels.** No "Oops", no apologies.
- **Ownership is always one of two words:** *Mine* or *Shared*.
- **Link-outs name the app:** "Open in Immich", never "Open externally".

## Color

Everything is cool-neutral and effectively monochrome. There are three ideas: surfaces are alpha-white over the desk, text follows a five-step ink ramp, and there are exactly three hues (accent, ok, danger).

### Ground and glass

| Token | Value | Use |
|---|---|---|
| `--desk` | `hsl(0 0% 3.5%)` | Page ground. Near-black, never `#000`. |
| `--desk-wash` | radial, `hsl(205 40% 11%)` at 92% / 112% | One faint cool wash, low right, so the glass has something to refract. Kept away from the header. |
| `--glass-well` | white · 3.5% | Nested groups inside a card, inputs, tracks |
| `--glass-card` | white · 5% | Default floating card |
| `--glass-raised` | white · 7% | Controls and chips that sit on a card |
| `--glass-scrim` | `rgba(10,10,12,0.55)` | Behind modal-ish overlays |

**Never use opaque grey fills.** A flat `hsl(0 0% 7%)` panel next to a glass card reads as a hole.

### Ink ramp

| Token | Value | Use |
|---|---|---|
| `--ink-1` | 97% | Titles, selected items (`--text-title`) |
| `--ink-2` | 88% | Primary labels and values |
| `--ink-3` | 76% | Body copy, answers (`--text-body`) |
| `--ink-4` | 66% | Secondary values |
| `--ink-5` | 57% | Meta, timestamps, column headers (`--text-muted`). **This is the floor.** |
| `--ink-on-accent` | 4% | Text on accent fills |

Nothing goes below `--ink-5`. It's the dimmest grey that still clears 4.5:1 on composited glass. Disabled states use `--ink-5`, not a lower value.

### Hairlines

`--line-faint` 5% (row separators) · `--line` 7% (dividers, wells) · `--line-strong` 10% (card borders) · `--line-hover` 24% (hovered controls).

### Semantic hues

Each hue comes as a set: a solid color, a foreground tint for text, a `-line` for borders and a `-fill` for backgrounds.

| Family | Solid | Meaning |
|---|---|---|
| Accent `hsl(210 100% 52%)` | `--accent`, `--accent-line`, `--accent-fill` | Primary button, selection, focus, "in context", Seafile source, live indicators, search glyph |
| OK `hsl(145 60% 48%)` | `--ok`, `--ok-fg`, `--ok-line`, `--ok-fill` | Healthy services, completed tool calls, shared access |
| Danger `hsl(0 60% 52%)` | `--danger`, `--danger-fg`, `--danger-line`, `--danger-fill` | Failures and destructive actions only. Never for emphasis. |

No gradients on components, no glows, no colored cards.

## Typography

There is one family: the platform system face (SF on Apple), with Inter as the cross-platform fallback. There is **no monospace**. An earlier direction set technical values in JetBrains Mono. At 9–10px it looked like decoration rather than data, so it was dropped. Technical values now use the UI face at meta size.

| Token | Spec | Sample use |
|---|---|---|
| `--text-display` | 600 · 30/1 · −0.03em | View title ("Files") |
| `--text-h2` | 600 · 21/1.25 · −0.026em | Detail-panel title |
| `--text-row-title` | 600 · 14.5/1.3 · −0.014em | Row / file name |
| `--text-body-sm` | 400 · 13.5/1.65 | Answers, body copy |
| `--text-row-desc` | 400 · 13/1.4 | Row description |
| `--text-meta` | 400 · 12/1.4 | Timestamps, token counts, sources |
| `--text-label` | 500 · 12/1 · +0.02em | Section labels |
| `--text-pill` | 500 · 11.5/1 | Pills |

Weights: 400 body · 500 labels and pills · 600 titles · 700 page headings only.
Tracking tightens as size grows (`-0.01em` global, down to `-0.04em` for display). Uppercase goes the other way (`+0.02em`, eyebrows `+0.2em`).

## Spacing, Layout, Radii

**Spacing scale.** 4 · 8 · 12 · 14 · 18 · 22 · 24 · 30 · 32 (`--space-1`…`--space-9`). It isn't a strict 4-pt grid. 14, 18 and 22 are there because the layout constants use them.

**Layout constants**

| Token | Value | Use |
|---|---|---|
| `--gutter-page` | 20px | Desk padding around everything |
| `--gutter-card` | 32px | Card inner padding |
| `--gap-card` | 14px | Between floating cards |
| `--row-pad-y` | 22px | Result-row vertical padding |
| `--row-gap` | 24px | Row column gap |
| `--bar-h` | 56px | Header / toolbar height |
| `--field-h` | 52px | Search field and chat composer |
| `--tap-min` | 44px | Minimum touch target |

**Radii nest.** An element inside a card uses a smaller radius than the card.

`--r-xs` 8 (chips, kbd) · `--r-sm` 10 (buttons, icon buttons) · `--r-md` 12 (wells, inline cards) · `--r-lg` 16 (nested cards) · `--r-card` 20 (floating cards) · `--r-panel` 22 (outer shell) · `--r-pill` 999.

The canonical nesting is **20 card → 12 well → 8 chip**.

## Elevation and Motion

There are two light sources: a deep drop shadow below and a 1px highlight on the top edge.

| Level | Tokens | Use |
|---|---|---|
| Flat | none | Rows and wells: hairline only, no shadow |
| Chip | `--shadow-chip` (0 8 20 / 35%), `--blur-chip` 10px | Menus, tooltips, selection toolbars |
| Card | `--shadow-card` (0 34 74 / 50% + inset 1px top 9%), `--blur-card` blur 34px, saturate 150% | App regions: sidebar, content, panels |
| Focus | `--focus-ring` (2px accent at 45%) | Keyboard focus on any control |

**Motion is mechanical.** `--ease-shutter` is `cubic-bezier(0.32, 0.72, 0, 1)`: fast start, soft stop. Panels slide over `--dur-panel` (200ms), and hover changes take `--dur-hover` (140ms). There's no fade, no bounce and no overshoot. Only two things loop: a 1.6s opacity pulse on the indexing dot and a 1.1s shimmer on loading skeletons.

### States

- **Hover:** the border brightens to `--line-hover`. Cards also lift 2px. No glow, no color shift.
- **Selected:** `--accent-fill` background plus a 2px `--accent` left bar on rows.
- **Focus:** `--focus-ring`, plus `--accent-line` border on fields.
- **Disabled:** text drops to `--ink-5`.

## Components

The design project ships four components (`components/core/`, each with `.jsx`, `.d.ts` and a prompt file). Nothing else exists on purpose. Dialog, Toast, Tooltip, Tabs, Select and Checkbox get added when a real screen needs them, not ahead of time.

**Behavior layer: Base UI** (`@base-ui/react`, adopted Oct 17, 2026). Interactive components that float, trap or move focus (menus, popovers, later Dialog, Tooltip, Select) wrap Base UI's unstyled parts: it handles positioning, portals, focus and keyboard, and our CSS handles every pixel, keyed on its `data-*` attributes. The wrappers are thin, in the style of shadcn/ui but with plain CSS and tokens instead of Tailwind. Built so far in `frontend/app/`: `Menu.tsx` (`Menu`, `MenuTrigger`, `MenuContent`, `MenuItem` with `tone="danger"`, `MenuSeparator`) and `Popover.tsx` (`Popover`, `PopoverContent` with an optional `anchor`, `PopoverTitle`, `PopoverDescription`, `PopoverClose`). A list of actions is a Menu; any other floating content is a Popover.

| Component | API | Rules |
|---|---|---|
| `Button` | `variant: primary \| secondary \| ghost`, `size: sm \| md \| lg`, `icon`, `full` | At most **one** primary (accent-filled) button per view. Secondary is a hairline on raised glass. Ghost is for tertiary or dismissive actions. Destructive actions use the danger fill/line/fg set. Icon buttons are 38px, or 44px on touch. |
| `Pill` | `tone: neutral \| muted \| accent \| ok \| danger`, `dot` | Shows status and source, never decoration. Accent means Seafile or "in context", green means shared or healthy. |
| `SegmentedControl` | `options`, `value`, `onChange`, `label` | For 2–4 peer views or filters. Virgil's only multi-choice control, so no dropdowns in the results header. |
| `SearchField` | `value`, `onChange`, `placeholder`, `shortcut` | The one semantic search input: accent `✳` glyph, `⌘K` chip, 52px tall. The placeholder asks for a description, not a filename ("Describe a file…"). |

### Composite patterns (from the spec page)

- **Floating card:** `--glass-card` + `--border-card` + `--shadow-card` + `--blur-card`, `--r-card`. Optional header strip with a `--line` bottom border.
- **Well:** `--glass-well`, `--line` border, `--r-md`, no shadow. Groups content inside a card.
- **List row:** flat, `--line-faint` separator. A file-type chip (36×28 outline, `PDF` / `EML` / `HEIC`), a title and description stack, and a source pill on the right. Selected rows get `--accent-fill`.
- **Chat pieces** (directly relevant to Phase 1):
  - *User bubble:* right-aligned, max 82% width, white 8% fill, 12% border, 18px radius, 14px text.
  - *Tool trace line:* a 5px `--ok` dot plus a meta line, e.g. `Read lease-2026-signed.pdf · 1.2 s`.
  - *Assistant answer:* no bubble. Plain `--ink-3` text at 14/1.65.
  - *Artifact card:* accent line and fill, a file-type chip, title plus `v2 · 2 edits`, and an "Open" link.
  - *Attachment chip:* raised glass, `--r-xs`, filename plus a `✕`.
- **Stat card:** a 30px/600 number plus a meta caption, a 4px accent progress track, and a meta footer with a danger-fg count.

### Iconography

There is no icon library. Icons are single Unicode glyphs in the UI face at 11–16px, so they follow the ink ramp automatically: `⌕` search, `↑` upload, `↓` download, `↵` send, `✕` dismiss, `≡` menu, `▶` video, `·` separator. Nav: `◔` Dashboard, `✳` Chat, `▤` Documents, `◈` Quizzes, `◎` Research, `▦` Files. If a real set is ever adopted, Lucide at 1.5px stroke is the closest match.

## Do / Don't

| Do | Don't |
|---|---|
| Float regions as separate cards, 10–14px apart | Wrap the app in a glass shell or blur the header |
| Use white-alpha surfaces so the desk wash shows through | Use the accent for decoration or headings |
| Keep text at `--ink-5` (57%) or brighter | Use mono type for technical values |
| Nest radii: 20 → 12 → 8 | Fade or bounce; panels slide on `--ease-shutter` |

## Inconsistencies Found in the Source

These are places where the spec page, the tokens, the component code and the readme disagree. Resolve them before porting, or the frontend will inherit them.

1. **Segmented control active state.** The readme lists "the active state of a segmented control" as an accent use. The spec page says *"Selected fill is white at 14%, not the accent"* and renders it that way. → Recommend **white 14%**. It fits the "one accent" principle better, and the spec page is newer.
2. **Disabled buttons.** The readme says disabled means `--ink-5` with *no opacity on the whole control*. `Button.jsx` sets `opacity: 0.45`. → Follow the readme and fix the component.
3. **Button sizing and ghost border.** The spec page's buttons are 12.5px with `9px 15px` padding and a transparent-bordered ghost. `Button.jsx` `md` is 13px with `12px 16px` padding, and its ghost has a `--line` border. → Pick one. The spec page's values look denser and more consistent with the rest of the page.
4. **Chip elevation uses an opaque grey.** The Chip level specimen is `hsl(0 0% 14%)`, which breaks "never opaque grey fills". There's arguably a reason for it: menus need to stay readable over busy content. → Either tokenize it as an intentional exception (`--surface-menu`) or switch to `--glass-raised` + `--blur-chip`. **Resolved (Oct 17, 2026):** glass alone let the sidebar text show through a menu, so menus and popovers use `--glass-raised` layered over an opaque `--desk` base (`linear-gradient(var(--glass-raised), var(--glass-raised)), var(--desk)`): readable, still the theme's colors, no new token.
5. **Desk wash position.** `--desk-wash` sits low right (92% / 112%), as the readme intends. The spec page's own background puts it at the *top* right (92% / 0%), right behind the header, which is exactly where the readme says it shouldn't go. → Use the token.
6. **`--gutter-card` 32px vs. actual card padding.** Every card on the spec page uses 20–26px padding. 32px looks like a Files-view-specific value. → Consider splitting it into `--gutter-card` (~22px) and a roomier content-card value.
7. **`--row-pad-y` 22px vs. spec rows.** The list-row specimen uses 13px vertical padding. 22px is the Files results table, sized for its two-line stack. → Probably two tokens: dense list rows and results-table rows.
8. **Eyebrow uppercase isn't in the type scale.** The rule exists (`--tracking-eyebrow`), but there's no `--text-eyebrow` token. → Add one.

## Gaps Relevant to Virgil Right Now

The design system was derived from the **Files** view. The current build is **Chat** (Phase 1), so a few things the chat shell needs aren't specified yet:

- **Code blocks in answers.** "No mono" was a rule about *metadata*. Chat answers render Markdown (`react-markdown` + `remark-gfm`), and code has to be monospace. → Carve out an explicit exception: `--font-code` for `pre`/`code` only, on a `--glass-well` background with `--r-md`. The legacy `--font-mono-legacy` token is a starting point.
- **Thinking / reasoning disclosure.** `page.tsx` has a collapsible `<details>` for model thinking. The closest pattern is the tool trace line. → Render the summary as a meta line (`thinking · 2.3 s`) and the body as a well with `--ink-4` text.
- **Generation stats.** The current `.stats` row (TTFT, tok/s, context use) already matches the voice rules: exact numbers with units in lowercase fragments. Style it with `--text-meta` at `--ink-5`. Keep `font-variant-numeric: tabular-nums`, which fits the "UI face at meta size" rule without needing mono.
- **Composer.** Not specified, but `--field-h` (52px) says "search and composer". → Build it as a `SearchField` sibling: well background, `--r-md`-ish radius, focus ring, `↵` send as an accent icon button (the one primary action in the view).
- **Light mode.** `globals.css` has a `prefers-color-scheme` light/dark pair. Aurora is dark-only; `Virgil Files Daylight` was an exploration, not a token set. → Decide whether Virgil is dark-only. It's a two-person homelab tool, so dark-only is a reasonable call and halves the token work.
- **Nav tabs.** The readme lists Quizzes, and the roadmap has an open decision about dropping learning features. Keep the nav glyph list in sync once that's decided.

## Adopting It in `frontend/`

The current `globals.css` is a warm stone palette (`#fafaf9` / `#1c1917`) with no relation to Aurora. Suggested order:

1. **Tokens first.** Copy `tokens/*.css` into `frontend/app/tokens/` and import them from `globals.css`, applying the fixes from the inconsistency list above. Self-host Inter (`next/font/local` or `@font-face`) instead of the Google Fonts `@import`. The server is a homelab reached over Tailscale and shouldn't depend on a CDN.
2. **Swap the ground.** `body` gets `--desk` + `--desk-wash`, and `--font-ui` with `-0.01em` tracking. Delete the old stone variables.
3. **Chat shell as one floating card.** `main` becomes a glass card inside `--gutter-page`, with the header sitting plain on the desk above it. That's enough to get the "floats on a desk" feel before a sidebar exists.
4. **Restyle the pieces in place.** Map the existing CSS classes onto the chat patterns: `.user` → user bubble, `.assistant` → plain `--ink-3` text, `.thinking` → trace line + well, `.stats` → meta, `form` → composer.
5. **Port the four components** as TSX (the `.d.ts` files are already the prop contracts) once a second screen needs them. Chat alone only needs the Button and the composer.

### Status (Sep 28)

Steps 1–4 are done for the chat screen. Tokens live in `frontend/app/tokens/*.css` and are imported by `globals.css`. The app is **dark-only** (the light/dark pair is removed), and Inter is self-hosted via `next/font`. Decisions applied from the inconsistency list: segmented/toggle selection uses white 14%, disabled buttons use `--ink-5` with no opacity, and the wash stays low right.

Tokens added beyond the design project, which should be pushed back to it:

| Token | Value | Why |
|---|---|---|
| `--accent-fg` | `hsl(210 100% 70%)` | Accent text on glass (links, accent pills). The design project used it as a raw value everywhere. |
| `--font-code` | `ui-monospace, "SF Mono", …` | Code blocks in answers, the only mono exception |
| `--text-answer` | 400 · 14/1.65 | Chat answer body (the spec's chat specimen) |
| `--text-eyebrow` | 500 · 11/1 | Uppercase eyebrow, pairs with `--tracking-eyebrow` |
| `--pad-card` | 22px | Real card padding. `--gutter-card` (32px) stays for roomy content views. |
| `--r-bubble` | 18px | User message bubble |

## Source Files

Design project: `Virgil Design System.dc.html` (the spec page) · `readme.md` (full rationale and content rules) · `styles.css` → `tokens/{fonts,colors,typography,spacing,radii,elevation,motion}.css` · `components/core/{Button,Pill,SegmentedControl,SearchField}` · `guidelines/*.card.html` (14 specimen cards) · `ui_kits/files/` (interactive Files screen) · explorations: `Virgil Files {Aurora,Daylight,Quiet,Tactile}`, `Virgil Views {Aurora,Quiet}`, `Virgil Chat Variations`. `support.js` is only the design-canvas runtime and has nothing to port.
