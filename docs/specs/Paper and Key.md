# Paper & Key

Nov 4, 2026 · @Matthew Herradura

Status: in force. Replaces the Virgil Hub Style Guide and Virgil Design System docs (deleted Dec 1, 2026; in git history) for how the frontend looks.
Source design: *Paper & Key, refined* (https://claude.ai/artifact/5QAacec2YCHVDYRAGyyEh5), boards `SystemRefined` for the rules and `PKDark` (row 7a) for exact sizes.
Related: [Frontend Architecture](Frontend%20Architecture.md), [Pages](Pages.md)

Warm glass over a background you choose. Calm by default; things move when something changes.

## 1. In code

| What | Where |
|---|---|
| Colors, type, blur, radii, layout, motion | `frontend/app/tokens.css`, dark on `:root`, light under `data-theme="light"` |
| Choosing the theme | `app/themes.ts` (before first paint), `app/ThemeSwitcher.tsx` |
| The background | `app/Background.tsx`; the choices are in `app/backgrounds.ts`, the files in `public/background/` |
| Saved settings (theme, background, opacity, fills, collapsed sidebar) | `app/Appearance.tsx`, per browser in localStorage |
| The Settings page | `app/settings/SettingsView.tsx` |
| Motion values for Motion components | `app/Rise.tsx` |

Layers, bottom to top: art, main container (`.stage`), side glass (`.sidebar`), cards (`.card`), keys and pills.

## 2. Rules

- **Blue means Virgil.** Only suggestions, fresh changes and offers. Links and focus rings use ink.
- **One raised thing in the chrome:** the sidebar's sliding key.
- **No text glow on light surfaces.** The container sets it; cream keys and bubbles reset it.
- **Anything Virgil wrote** is Newsreader with a margin rule and a mono line under it.
- **Home doesn't move** unless something changed or you hover.
- **Blur:** a parent with opacity below 1 cuts its children's backdrop blur off from the art, so animate each glass surface itself, never a wrapper around several. `Rise` is built for this.
- **CSS or Motion:** hovers, colors and the sidebar key are CSS transitions. Use Motion for arrivals and for anything that animates out before it's removed.

## 3. Where the code differs from the boards

| Choice | Why |
|---|---|
| Virgil's chat replies are Newsreader prose, not Geist in a bubble | The system board's rule for Virgil's writing wins over the prototype's chat. Long answers with code and tables also read better without a 72% wide bubble. |
| Light theme's art defaults to 30% opacity, not 70, and each theme remembers its own | Most of the art is dark, and dark text over it at 70% is unreadable. |
| Cards default to 80% fill, not 60%; the sidebar keeps the design's 70% | Video is brighter than the design's mostly black art, and cards hold the text. Settings changes both. |
| Conversations has no main container or screen header, just the chat card | Chosen once the design was on screen: the chat gets the full height. Home and Settings keep the container. |
| The sidebar collapses to a 64px icon rail, at the panel timing (480 ms) | Not in the design. The conversation list hides, because its rows all share one icon. |
| Theme has a System option; no Your image, Step away or Leaves move in Settings | System already existed. The others aren't built; "Background moves" stands in for Leaves move. |
| The account menu has Settings and a theme switch only | Switch user, Devices, Step away and Sign out have nothing behind them yet. |
| Conversation list stays in the sidebar, no Ask Virgil panel | There are no pages for a panel to sit beside yet. |
| The topic ring shows recent conversations, labelled "Recent" | Placeholder until [Pages](Pages.md) Slice 2 replaces it with the Topic Field. Height is recency, and blue marks activity in the last day. |

## 4. Not built yet

The design also covers these; they wait for what they depend on: Step away, the ASCII tree and uploads, Workshop, living pages / Topic Field ([Pages](Pages.md)), errands, Needs you, toast, responsive sidebar.

## 5. Tokens

Every token in `frontend/app/tokens.css`, by group, with what it's for. Colors and shadows are listed by name only: their dark and light values are in the file and change with the theme. Sizes and timings are the same in both themes, so they're listed here. Update this section whenever a token is added, renamed, removed or changes meaning.

### Text

| Token | Use |
|---|---|
| `--ground` | Page ground behind everything |
| `--ink` | Headings, links, focus rings, the primary key's fill |
| `--ink-soft` | Virgil's prose |
| `--body` | Body text |
| `--muted` | Secondary text, labels |
| `--placeholder` | Input placeholders |
| `--off` | Disabled, e.g. the send key with nothing to send |

### Glass and keys

| Token | Use |
|---|---|
| `--card-fill`, `--sidebar-fill` | Glass opacity (0–1); Settings changes both. Dark 0.8 / 0.7, light 0.8 / 0.8 |
| `--card-glass`, `--side-glass` | Card and sidebar glass, built from the fills above |
| `--raised-key` | Raised keys, e.g. the sidebar's sliding key |
| `--bubble` | Opaque panels: popovers, menus |
| `--on-primary` | Text on the primary key |
| `--avatar`, `--avatar-ring` | Account avatar and its ring |
| `--switch-off` | A toggle switch in the off position |

### Wash and lines

| Token | Use |
|---|---|
| `--wash`, `--wash-soft` | Hover and selected backgrounds; soft is the sidebar's hover |
| `--line`, `--line-strong` | Dividers and borders |
| `--track` | Progress tracks, input rings |
| `--rule` | Virgil's margin rule |
| `--dot-idle` | Status dot when nothing is happening |
| `--highlight` | Inset top light on raised surfaces (used by the shadows) |
| `--scrollbar` | Scrollbar thumb |
| `--backdrop`, `--surface-inset`, `--shadow-thumb` | Modal/drawer backdrops, inset code/call surfaces, slider thumb shadow |
| `--away-glass`, `--away-shadow` | Step away's summary card, over full-strength art |

### Virgil and status

| Token | Use |
|---|---|
| `--virgil`, `--virgil-text`, `--virgil-fill` | The one blue: suggestions, fresh changes, offers. Nothing else (§2) |
| `--done`, `--done-wash` | Finished, healthy |
| `--attention`, `--attention-wash` | Failed, needs you |
| `--slow`, `--slow-wash` | A call over the slow mark: amber, not alarm |
| `--stage-agent`, `--stage-agent-wash`, `--stage-decision`, `--stage-decision-wash`, `--stage-reply` | A turn's stages (`app/jobs`): agents, orchestrator decisions, the reply (`--stage-reply` is `--done`) |

### The ring's blocks (Home's topic ring)

| Token | Use |
|---|---|
| `--ring-fill`, `--ring-line` | The ring's ground and outline |
| `--block-top`, `--block-left`, `--block-right`, `--block-line` | A block's three faces and edge |
| `--block-fresh-*` (`top`, `left`, `right`) | A block with activity in the last day (blue) |
| `--block-hot-*` (`top`, `left`, `right`) | The hovered block (`RecentRing.tsx`) |

### Main container and shadows

| Token | Use |
|---|---|
| `--container-0`, `--container-1`, `--container-2` | The main container's gradient stops over the art |
| `--container-edge` | The container's inset edge |
| `--text-glow` | Glow that keeps text readable on the container; reset on cream keys and bubbles (§2) |
| `--shadow-side` | The sidebar |
| `--shadow-card` | Cards |
| `--shadow-key` | Raised keys |
| `--shadow-nav-key` | The sidebar's sliding key |
| `--shadow-primary` | The primary key |
| `--shadow-float` | Popovers and menus |
| `--sink` | A pressed-in well |

### Type

| Token | Font | Use |
|---|---|---|
| `--font-serif` | Newsreader | Anything Virgil wrote (wordmark, replies, Step Away, agent summaries) |
| `--font-ui` | Geist | The interface (including screen and section titles) |
| `--font-mono` | JetBrains Mono | Code, numbers, the line under Virgil's writing |
| `--text-xs` .. `--text-display` | `11, 12, 13, 14, 16, 20, 30px` | Canonical type scale (`--text-ui` is `13px`, `--text-display` is `30px`) |
| `--leading-tight`, `--leading-ui`, `--leading-prose` | `1.2`, `1.5`, `1.65` | Line heights |

### Spacing

| Token | Value | Use |
|---|---|---|
| `--space-1` .. `--space-8` | `4, 8, 12, 16, 20, 24, 32px` | 4px spacing grid |
| `--pad-card`, `--pad-card-compact`, `--pad-row` | `16×20`, `12×16`, `8×12px` | Standard surface paddings |
| `--gap-tight`, `--gap-control`, `--gap-section`, `--gap-page` | `4, 8, 16, 24px` | Standard layout gaps |

### Blur

| Token | Value |
|---|---|
| `--blur-side` | `blur(14px) saturate(120%)` |
| `--blur-card` | `blur(10px) saturate(130%)` |

### Radii

| Token | Value | Use |
|---|---|---|
| `--r-container` | 16px | Main container |
| `--r-side` | 14px | Sidebar, the chat, the stage, side panels |
| `--r-card` | 12px | Cards |
| `--r-well` | 10px | Wells, inputs |
| `--r-key` | 10px | Keys |
| `--r-status` | 6px | Small tags: `.pill`, `.chip` |
| `--r-pill` | 999px | Fully rounded ends |

### Layout

| Token | Value | Use |
|---|---|---|
| `--frame` | 8px | Padding between the window edge and the app; also where side panels and the expanded Playground stand off the edge |
| `--column-gap` | 8px | Gap between sidebar and content, and between panels and cards side by side |
| `--sidebar-w` | 248px | Sidebar, open |
| `--sidebar-rail-w` | 64px | Sidebar, collapsed to the icon rail |
| `--reading-w` | 720px | Max width of the chat and other reading columns |

The layout is **tight**: panels still float on the art, but the space between them is kept small so it goes to content (December 2026; it was a 20px frame, 16px gaps and 22px screen padding). A screen (`.stage`) pads its content 12×14px with a 12px gap; scrolling screens leave 20px at the foot. Under 760px the frame is 6px and a screen pads 10px.

### Motion

The same values for Motion components are in `app/Rise.tsx`; change both together.

| Token | Value | Use |
|---|---|---|
| `--ease` | `cubic-bezier(0.32, 0.72, 0, 1)` | Every transition |
| `--t-press` | 140ms | Key press |
| `--t-hover` | 220ms | Hovers and color changes |
| `--t-menu` | 300ms | Menus and popovers |
| `--t-nav-key` | 460ms | The sidebar's sliding key |
| `--t-panel` | 480ms | Panels, the sidebar collapsing |
| `--t-art` | 500ms | Changing the background |
| `--stagger` | 28ms | Delay between menu items arriving |

### Background

| Token | Use |
|---|---|
| `--art-opacity` | Default art opacity: 0.7 dark, 0.3 light. Each theme remembers its own (§3) |
