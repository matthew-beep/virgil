# Pages-first — Canvas vs Style Guide

### Oct 29, 2026

> **Status (Dec 9, 2026): archived.** Historical reconciliation record between the Oct 29 `"Virgil — pages first"` canvas boards (`Pf*.dc.html`) and the pre-Paper & Key style guides (Hub Style Guide / Pages-first guide). Superseded visually by [Paper and Key](../specs/Paper%20and%20Key.md) and architecturally by [Pages](../specs/Pages.md) (living topics + Working Table, replacing the `720px doc + 380px chat panel` split).

Where the **"Virgil — pages first"** rows of the Virgil Console canvas (boards 1–12, the `Pf*.dc.html` files) and the **Pages-first style guide** (not in the repo yet) disagree, and what was done about each.

Canvas: https://claude.ai/artifact/DbroXP1L5JA6qtwmhKz1kf (version 78 has the fixes below). All 14 `Pf*` boards are copies of one app that open on a different screen (`screen`, `user`, `mode` props), so every fix is made in all 14 files.

Related: [Paper and Key](../specs/Paper%20and%20Key.md), which replaced the Virgil Hub Style Guide these fixes were made against.

---

## What already matches

Tokens in both themes (`bg`, `paper`, `ink`, `body`, `sub`, `done`, `line`, `line2`, `edge`, `tile`, `chipBg`, `sel`, `bubble`, `insBg`, `delBg`, `linkLine`, status colors), the 1120px card, 720px reading column, 380px chat panel, Virgil's margin rule + mono meta line + "Why is this here?", the "just changed" tint, Offer / Proposal patterns, dashed running-errand rows, shimmer placeholders, and the History / Conversations / Trace screens.

## Fixed on the canvas (guide was right)

| # | Was on the canvas | Guide rule | Now |
|---|---|---|---|
| 1 | Account avatar filled with `accent` | Accent only for Undo, "new", suggestion labels, drag-over | `chipBg` fill, `ink` initial |
| 2 | Sidebar "building…" note in `accent` | Same; only "new" is blue | "building…" in `sub`; "new" stays `accent` |
| 3 | "This isn't on a page yet… Make this a page" had a dashed `line2` outline | Offers are an `insBg` box with an accent rule; dashed means running / placeholder | `insBg` + `inset 2px 0 0 accent`, text in `ink` |
| 4 | Trace view put the user's bubble on the left | Not stated (see guide gap G4) | Right-aligned, same corner radii as the chat panel |
| 5 | Flow titles at 32px (trace) and 40px (errand that found little) | Not stated (see guide gap G3) | 34px and 36px |
| 6 | Household owner chip in `wait` color | Guide said "Household in wait colour", but also "status always with a word" | Plain `body`. Amber reads as "check this"; "Household" isn't a warning. **Change the guide's owner-chip line to match.** |

## Left on the canvas on purpose

- **"Restore N removed" link in `accent`** (setup preview). It's an undo, which the guide allows.
- **The running-errand token `run` is still accent blue** in the palette, but nothing on these boards uses it; running rows already use `sub` + spinner. Drop `run` from `themes.ts` at handoff, or set it to `sub`.
- **Checked checkboxes are accent-filled** (`boxOn`). That comes from the Hub guide ("checked boxes" in the accent). The pages-first guide's accent list leaves it out, so the two guides disagree. See G1.

## Gaps in the guide (canvas is fine, guide should say more)

| # | Gap | Suggested wording |
|---|---|---|
| G1 | Accent list doesn't mention checked boxes, which the Hub guide puts in the accent | Add "checked boxes" to the `accent` row, or decide they go neutral (`ink` fill) and change `boxOn` |
| G2 | Light `wait` `#B07A1E` is ~3.4:1 on `paper`, and it's used for text ("couldn't read this date — check it") | Use `#8A5F12` (~5.2:1) for light-mode `wait` text; keep `#B07A1E` for outlines and dots |
| G3 | Type table covers page titles (44–46) and the Home date (48) only | Add **Flow title: Newsreader 400, 34–36px**: setup, conversation, trace, errand result |
| G4 | No rule for which side the user's bubble sits on | "The user's bubble is always right-aligned, radius 16/16/6/16" |
| G5 | `done` is ~3.4:1 (light) / 3.2:1 (dark), below 4.5:1 for text | State that it's only for completed tasks, struck through, and never for other text |
| G6 | No minimum height for controls; conversation rows are 30px, small buttons 32–34px | Set a minimum, e.g. 36px on desktop, 44px for anything used on touch |
| G7 | Owner chip described as "Household in wait colour" | Change to "Household in `body`, on `chipBg`" (see fix 6) |
