# Paper & Key

Nov 4, 2026 · @Matthew Herradura

Status: in force. Replaces [Virgil Hub Style Guide](Virgil%20Hub%20Style%20Guide.md) and [Virgil Design System](Virgil%20Design%20System.md) for how the frontend looks.
Source design: *Paper & Key, refined* (https://claude.ai/artifact/5QAacec2YCHVDYRAGyyEh5), boards `SystemRefined` for the rules and `PKDark` (row 7a) for exact sizes.
Related: [Frontend Architecture](Frontend%20Architecture.md)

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
| The topic ring shows recent conversations, labelled "Recent" | There's no topics data. Height is recency, and blue marks activity in the last day. |

## 4. Not built yet

The design also covers these; they wait for what they depend on: Step away, the ASCII tree and uploads, Workshop, pages, errands, Needs you, Ask Virgil panel and launcher, toast, responsive sidebar.
