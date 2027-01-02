# Virgil: the page model

Written Dec 29, 2026. Last rewritten Dec 30, 2026: **pages come first**, pages can have pages inside them, and anything with rows is a table. Working direction, not final. Nothing here is built unless the status table says so.

**This doc is the why and the shape. [Page Format](Page%20Format.md) is how it's stored,** and wins where they differ.

**Canvas:** https://claude.ai/artifact/58yfhStcatayhupZKjyte4. Row F is this model, as one clickable prototype. Row E is the step before it and still says "tracker" where this says table. Rows A to D are earlier versions kept for comparison.

## 1. The idea

**You go back for the thing, not the chat it came from.**

A chat called "Increase chest volume" produced a workout plan. The plan gets reopened again and again, but the only way to find it is to remember the title of a question asked once.

So Virgil is a workspace that builds and organizes itself out of conversations. In Notion you do the upkeep. Here pages come out of chats, what you reopen rises to the top, and you find things by asking.

## 2. Words

- **Page:** what you have. Fitness, Virgil, a trip.
- **Block:** what's on a page. Text, tables, forms, charts, tasks, diagrams, code.
- **Table:** anything with rows. A log is a table with a date.
- **Component:** a reusable card built from controls, by you or Virgil.
- **Library:** the list of everything, including diagrams and code that aren't on a page.
- **Chat:** how things get made and changed.

"Artifact" and "project" aren't words the UI uses. A project is a page that has grown.

## 3. Pages inside pages

One level deep. Example:

- **Fitness:** goals, schedule, this week
  - **Lifting:** plan, log, bench chart
  - **Basketball**, **Calisthenics:** sections on Fitness until they need a page

**Pages inside show as tabs** under the outer page's title: Overview, Lifting, Basketball. A card can have tabs too, for different views of one thing, like a log and its chart.

**Start as a section, split later.** A section gets its own page once it has its own plan or log. "Give this its own page" moves it, with Undo. Something that fits two pages lives on one and shows on the other.

## 4. What a chat knows

| Chat is on | In the prompt | Opened only when needed |
|---|---|---|
| Nothing | Nothing extra | Any page, by search |
| A page inside another (Lifting) | That page, and the notes on its parent | Other pages |
| A page with pages inside (Fitness) | That page, and a short summary of each one inside | The full pages inside |

**A chat belongs to one page, or none.** Opening a recent chat opens its page with that chat beside it. A chat with no page opens by itself, and its answer can be put on a page, which moves the chat there too.

The page is the context source. "Basketball tomorrow, should I do legs today?" works on Fitness because it can see both.

## 5. Logging

**The plan and the log are two tables.** The plan is what you intend. The log is what you did. Changing the plan never changes the log.

- **For lifting, one row is one set.** The phone saves each set as you tick it, so nothing waits for Finish.
- **"Pull day" is a form** that starts from the plan, with weights from last time.
- **Charts, bests and "last time"** are worked out from the rows every time.
- **No signal:** the phone keeps rows and sends them later, without saving any twice.
- **Adding something to track** never needs a database change. The list of fields is data too.

## 6. Building blocks

1. **Controls:** button, text, bar, dropdown. React.
2. **Components:** controls put together and saved as data.
3. **Blocks:** table, form, chart. React.
4. **Code block:** anything else, in a sandbox.

**Virgil can make components, because a component is data and not code.** It can't invent a control. How much of this to rely on depends on the model test in [Page Format](Page%20Format.md) §10.

**Layout is a few named choices:** block widths, groups that stack blocks in a column, and rows, columns and grids inside components. Pages adjust to small screens by themselves.

**Keep the set small.** Add a block or control only when two different pages need it and the existing ones can't do it.

## 7. Style

Each page can have its own background and accent color, and a block can have its own accent. Anything not set comes from the app's settings. Blue stays Virgil's. No custom CSS outside a code block.

## 8. Editing

**Everything Virgil can do, you can do by hand.** Chat is a shortcut. It doesn't run the other way: deleting, archiving and sharing stay yours alone.

- **Pages open in view mode.** You can still log things and tick off tasks. **Edit** turns on moving, resizing, adding and styling.
- In edit mode you can add a new block, or bring in something from the Library. It's the same one everywhere, not a copy.
- Virgil's changes are marked and can be undone.
- Two things side by side at most.
- The gap today is diagrams, which Virgil can edit and you can only view.

## 9. Navigation

**Sidebar:** Home, Tasks, Library, then Yours, then recent chats. New chat and Search are icons at the top. Settings is on the account card.

- **Yours** fills itself with pages you open more than once, with a way to say no. Only outer pages are listed. Opening one goes to the tab you used last.
- **Search** gives the answer first, with the page under it.

## 10. Research

Virgil asks up to three questions, shows a plan, and runs once you approve. For something like a trip, the result fills a table of places you can keep or remove, each with its source, not one long report.

## 11. Sharing

Decided: two people can share a page, and both can get to what's on it. The rest is proposed.

1. **A link to view.** Covers most of a trip. The page has to be reachable from outside the network.
2. **Accounts, so others can edit and ask Virgil.** Needs login first.

Chats stay private. Virgil uses only what the person asking can see. Home, Yours and Tasks stay personal.

## 12. What exists in the repo

Checked Dec 30, 2026, at `3b36dbe` on `main`.

| Piece | Status |
|---|---|
| Diagrams | Built, saved with versions. You can view them but not edit them |
| Tasks | Built, with an optional project, one level of subtasks, and change history |
| Projects | Create, rename, archive. No screen for one project |
| Controls in Paper & Key | Button, select, switch, menu, dialog, tabs, segmented control, card, pill and more. Number box, text box and date field added on `feat/page-try`. Missing: checkbox, table |
| Backgrounds | Ten, set for the whole app and saved in the browser |
| Charts | Recharts is installed |
| Playground | Built, but code isn't saved |
| Page format | On `feat/page-try`: the rules (`app/pages.py`, `POST /api/pages/check`) and a sandbox at `/pages/try` that draws text, table, form and chart blocks, with a layout edit mode. Nothing is saved |
| Pages that save, tables, components, Yours, Search | Not built |

## 13. Build order

1. **Run the model test** (`evals/page_ops`).
2. **Pages with text, tables and forms,** edited by hand, with the phone screen for logging.
3. **Virgil's tools** for reading and changing pages.
4. **Charts, page styles, and Search** that answers from pages and tables.
5. **Yours,** and pages inside pages.
6. **Components,** sooner if the test goes well.
7. Diagrams and code on pages, research that fills a page, and sharing.

**Test for steps 2 and 3:** log a real workout from the phone at the gym, then ask Virgil what you lifted.

## 14. What this changes in the specs

- **Core Model §2** keeps pages and projects separate. Here a project is a page.
- **Pages** describes topics with one conversation each. Here a page has any number of chats.
- **Pages** §2 already chose typed blocks over generated UI. The page format keeps that and adds components.

## 15. Still open

- Do existing projects become pages at step 2 or step 5?
- Does the phone screen need to be an installed web app to work without signal?
- Does "Yours" need pins as well?
- More in [Page Format](Page%20Format.md) §12.
