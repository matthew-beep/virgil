# Step Away Pond

Nov 3, 2026 · @Matthew Herradura

Status: proposal; the pond isn't built. The step-away view it would live in is built (`frontend/app/StepAway.tsx`, Nov 8, 2026): the sidebar and main container clear off, leaving the background art and a summary card. The pond can replace that art. The placement in §2 is a recommendation and isn't confirmed (§7).
Roadmap: Later / Parallel Tracks. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [Paper and Key](Paper%20and%20Key.md), [Frontend Architecture](Frontend%20Architecture.md)
Source design: *Virgil Console* canvas, "★ Baseline · Paper & Key": https://claude.ai/artifact/DbroXP1L5JA6qtwmhKz1kf

How to bring the ASCII koi pond from `~/projects/koi-pond` into the console.

## 1. Which scene

Two ASCII scenes exist, both Three.js 0.187 drawn as coloured monospace glyphs through a tilt-shift lens. Neither is a git repository, so the code gets copied rather than linked.

| | `koi-pond` | `harbour-diorama` |
|---|---|---|
| JS, gzipped | 150 KB | 162 KB |
| `dist/` | 588 KB, code only | 5.2 MB, with CC0 textures |
| Interaction | Click to feed, wakes follow the cursor | Walk a figure, light up boats |
| Light theme | Light water mode (`?light`) | None found |

**Use the koi pond.** It's lighter, has no assets to carry, and has a light mode. The baseline also already offers a `pond` background with click-to-feed, drawn in plain 2D.

## 2. Where it goes

**Recommended: a step-away screen on Home.** The baseline designs this already. A "Step away" button in the Home header slides the sidebar and card off, leaving the full pond and a small panel with a "Back home" button.

- The scene gets the whole screen, which its camera and blur are built for.
- It only uses the GPU while it's on screen.
- Its code only loads on Step away, so Home stays fast.

Rejected for now:

| Option | Why not |
|---|---|
| Live background behind Home | At 1440px the card covers nearly everything, so a full-screen GPU scene would run constantly to show a thin strip. Showing more means shrinking the card or making it see-through, which hurts readability. Could be added later for wide monitors, reusing the same component. |
| Banner inside the Home card | Cheap and always visible, but the camera and tilt-shift blur are made for a full screen, so it would need rework and may read as a blurry strip. Mock it up first if the pond should be visible every time Home opens. |

## 3. The component

Wrap the scene so React controls its lifetime:

```ts
mountPond(container: HTMLElement): {
  setLight(on: boolean): void;
  pause(): void;
  destroy(): void;
}
```

The fish, water and shaders in `main.js` (749 lines) stay as they are. The changes are in `main()`, the setup code at the bottom:

| Today | Change to |
|---|---|
| Appends its canvas to `document.body` | Appends to `container` |
| Sizes to the window, listens for window `resize` | `ResizeObserver` on `container` |
| Space and H listeners on the whole page | Remove. They'd interfere with typing anywhere in Virgil. |
| Settings panel, FPS readout, hint text, `#load` | Remove |
| `requestAnimationFrame` loop that never stops | Keep the frame id, and cancel it in `pause` and `destroy` |
| No teardown | `destroy` removes listeners and disposes geometries, materials, textures and the renderer |
| No reduced-motion handling | Respect `prefers-reduced-motion` (§4) |

`destroy` has to really work: Strict Mode mounts components twice in dev, so a leak shows up immediately.

## 4. In the frontend

- Add `three` to `frontend/package.json`, and put the scene in its own folder under `frontend/app/`.
- Import it dynamically on Step away, in the browser only, so `three` is never part of a normal page load.
- `setLight` follows the theme token choice in `themes.ts`, including the System option.
- Reduced motion: show a still frame of the scene instead of the animation. No WebGL: the step-away panel on the plain desk background. The scene currently reports a missing WebGL2 through `#load`, which goes away, so this needs its own path.
- Keep the Step away panel in the app's own markup, not inside the scene.
- Carry over `LICENSE-template.txt`, the MIT notice for the template the scene started from. Three.js is MIT too.

The glyph atlas is drawn at load from a system monospace font. It could use JetBrains Mono to match the app, but that's optional.

## 5. Build order

1. Copy the scene in and add `mountPond`, with no UI: a throwaway page that mounts and destroys it repeatedly, to prove the cleanup.
2. Add the Step away button, the slide-away motion and the Back home panel.
3. Theme, reduced motion and the no-WebGL path.

## 6. Exit check

- Step away and Back home, repeated 20 times, doesn't leak WebGL contexts or log console errors.
- Typing Space or H anywhere in Virgil does nothing to the pond.
- Loading Home doesn't download `three`.
- Switching the theme switches the water.
- The frame rate holds on the Mac this runs on. **Not measured yet:** the only render so far was headless Chrome, which isn't a fair test of a real GPU. The scene does lower its own quality below 54 fps.

## 7. Open question

Is a step-away screen what's wanted, or should the pond be visible every time Home opens? If it's the second, try the banner before a live background.
