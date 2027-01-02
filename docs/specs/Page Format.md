# Page Format

Dec 30, 2026 · @Matthew Herradura

Status: draft. Built so far: the rules (`backend/app/pages.py`, `POST /api/pages/check`) and a sandbox at `/pages/try` that draws text, table, form and chart blocks from hand-written JSON, with rows kept in the browser only. Nothing is saved yet (§9). The model test (§10) hasn't run: `evals/page_ops` isn't in the repo.
Related: [Page Model](Page%20Model.md) (the why), [Diagrams](Diagrams.md) (the pattern this copies), [Pages](Pages.md), [Core Model](Core%20Model.md), [Paper and Key](Paper%20and%20Key.md), [Playground](Playground.md), [Tasks](Tasks.md)

How a page is stored as data, so that you and Virgil can both build one, and Virgil can make its own components without writing code.

## 1. The idea: a page is data, and the app draws it

A page is JSON that lists blocks. The app has a React component for each block type and draws what the list says. Virgil never writes UI code for a page. It changes the list.

This is how enteliVIZ DG5 files work, and three things are different on purpose:

| DG5 | Here | Why |
|---|---|---|
| References are paths, such as `@parent.DI.value` | References are keys that never change | Moving something doesn't break it |
| A wrong reference can fail silently | A save is refused, naming what does exist | You find out right away, and the model can correct itself |
| Dataflow blocks hold logic | No logic. A short list of ways to read a value | Dataflow would make this its own programming language |

**Four layers:**

1. **Controls:** card, text, bar, button. React, built once.
2. **Components:** controls put together and saved as data. Yours or Virgil's.
3. **Blocks:** table, form, chart and the rest. React.
4. **Code block:** anything else, sandboxed ([Playground](Playground.md)).

## 2. A page

```json
{
  "version": 1,
  "title": "Lifting",
  "style": { "background": "jdm", "accent": "#E8863A" },
  "blocks": [
    { "key": "log_form", "type": "form", "table": "log", "prefill": { "table": "plan" } },
    { "key": "best_bench", "type": "component", "use": "big_number", "width": "half",
      "props": {
        "label": "Best bench",
        "value": { "bind": { "table": "log", "field": "weight",
                             "where": { "exercise": "Bench press" }, "pick": "max" } }
      } },
    { "key": "bench_chart", "type": "chart", "width": "half", "table": "log",
      "x": "date", "y": "weight", "where": { "exercise": "Bench press" } }
  ]
}
```

- **Order is the list's order.** Blocks that fit in one row sit side by side (§7).
- **Keys** are lowercase words with `_`, made from the name when something is created. **A key never changes.** Renaming changes the title.
- **`version`** is the format's version. When the format changes, old pages are upgraded when read, so they keep working.

## 3. Blocks

Every block may have `title`, `density` (`compact`, `roomy`), `accent`, and the layout settings in §7: `width`, `in`, `show_on`.

| Type | Needs | May have |
|---|---|---|
| `text` | `text` (Markdown, no HTML) | |
| `table` | `table` | `columns`, `limit`, `sort`, `where` |
| `form` | `table` | `prefill` |
| `checklist` | `table`, `done` (a yes or no field) | `where` |
| `chart` | `table`, `x`, `y` | `where` |
| `tasks` | | |
| `diagram`, `code` | `ref`, such as `D-7` | |
| `page` | `ref`, a page's key | |
| `component` | `use` | `props` |
| `group` | | `direction`, `gap` |

- **A form always has Save, and a table always has Add a row.** Nobody has to place them.
- **`prefill`** starts a form from another table, such as today's exercises from the plan. It's the only link between tables.
- A big number isn't a block. It's a component.
- **`page` is a link to another page.** Diagrams, code, tables and pages are always the same one everywhere, never a copy.

## 4. Tables

Anything with rows: a workout log, a plan, places on a trip, groceries. A log is a table with a date field.

```json
{ "key": "hoops", "name": "Basketball", "fields": [
  { "key": "date", "name": "Date", "kind": "date" },
  { "key": "minutes", "name": "Minutes", "kind": "number", "unit": "min" },
  { "key": "felt", "name": "Felt", "kind": "choice", "options": ["Good", "OK", "Rough"] } ] }
```

**The kind picks the control,** so nobody chooses one:

| Kind | Control | In `components/ui` |
|---|---|---|
| `choice` | `SegmentedControl` for 2 or 3 options, else `Select` | Yes |
| `yes_no` | `Switch`, or a checkbox in a checklist | Switch yes, checkbox no |
| `number` | Number box with − and + | No |
| `text` | Text box | No |
| `date` | Date picker | No. Tasks has its own |

**Changing what a table holds:**
- **Add a field:** older rows are blank there.
- **Rename:** the name changes, the key doesn't.
- **Remove:** the field is hidden and its values are kept. Virgil can't do this, only you. The app lists the blocks that use it first.
- **Change its kind:** not allowed. Add a new field.

## 5. Bindings

A binding reads one value out of a table:

```json
{ "bind": { "table": "log", "field": "weight", "where": { "exercise": "Bench press" }, "pick": "max" } }
```

- **`pick`:** `latest`, `first`, `max`, `min`, `sum`, `average`, `count`. `count` needs no field.
- **`where`:** fields that must equal a value, plus `last_days`.
- **Worked out in SQL each time and never saved,** so it can't disagree with the table.
- **The model never does the arithmetic.** It writes the binding, and the server reads it.
- No formulas, no joins and no bindings that depend on each other.

## 6. Components

```json
{ "key": "big_number", "name": "Big number",
  "props": { "label": "text", "value": "number" },
  "root": { "type": "card", "children": [
    { "type": "text", "size": "sm", "tone": "muted", "text": { "prop": "label" } },
    { "type": "text", "size": "xl", "text": { "prop": "value" } } ] } }
```

| Control | Takes |
|---|---|
| `card`, `row`, `column`, `grid` | `children`, and layout settings (§7) |
| `text` | `text`, `size` (`sm`, `md`, `lg`, `xl`), `tone` (`normal`, `muted`, `accent`) |
| `bar` | `value`, `max` |
| `button` | `label`, `action` |
| `divider` | |

- **Data comes in only through props.** Bindings go on the block that uses the component. That's what lets one component show your bench on one page and your squat on another.
- **Button actions:** `open_page`, `add_row`. A new one is added in code, never by a page.
- At most 40 controls, 5 deep. No components inside components, and no repeating over rows. Use a table block for lists.

**When Virgil makes one:**
1. It looks for a component that already fits.
2. If there isn't one, it creates one and a block that uses it, in a single edit.
3. You see it before it's saved, then keep it, change it or drop it.
4. It starts out on that page only. You choose when to make it available everywhere.

**Editing a component changes every page that uses it.** The app says how many first, and offers a copy for just this one. An edit that would break a page, such as removing a prop it fills, is refused and names the page.

**Virgil can't invent a control.** If it needs one, it says so. Then it's a code block, or you add the control in React.

## 7. Layout

Layout is a few named choices, not CSS. The names map to flexbox and grid, and the spacing comes from Paper & Key, so pages line up with each other and a small model has little to get wrong.

### 7.1 On a page

| Setting | Values |
|---|---|
| `width` | 1 to 12 columns, or a name: `third` (4), `half` (6), `two_thirds` (8), `full` (12, the default) |
| `in` | The key of a `group` block |
| `show_on` | `all` (the default), `phone`, `wide` |

- **Blocks fill rows in order** on a 12-column grid. A block that doesn't fit starts a new row.
- **Use a name when one fits.** The names cover most pages and are hard to get wrong; a number is for the rest, like a quarter (3) or a 3 + 9 split.
- **A `group` is a column of blocks.** It's how a form with a plan under it sits beside one tall log. `direction` can also be `row`, or `tabs` (§7.4). Groups don't go inside groups, as in diagrams.
- **Blocks point at their group,** so the page stays a flat list and moving one is a single small edit. Removing a group keeps its blocks.

```json
[
  { "key": "left", "type": "group", "width": "half" },
  { "key": "log_form", "type": "form", "table": "log", "in": "left" },
  { "key": "plan_table", "type": "table", "table": "plan", "in": "left" },
  { "key": "log_table", "type": "table", "table": "log", "width": "half" }
]
```

### 7.2 In a component

| Control | Settings | CSS |
|---|---|---|
| `row` | `gap`, `align`, `justify`, `stack` | `flex-direction: row`, and it wraps |
| `column` | `gap`, `align` | `flex-direction: column` |
| `grid` | `gap`, `min` | `repeat(auto-fit, minmax(min, 1fr))` |
| Any control | `grow` | `flex: 1` |

- `gap`: `none`, `sm`, `md`, `lg`. `align`: `start`, `center`, `end`, `stretch`. `justify`: `start`, `center`, `end`, `between`. `min`: `sm`, `md`, `lg`.
- No pixel sizes and no absolute positions.

### 7.3 Small screens

**It works without anyone setting it up.** The rules are the app's:

| Space for the page | Blocks |
|---|---|
| Under 520 px | Every block is full width, in the list's order. Groups become part of the list |
| 520 to 900 px | A half (6) stays half. Every other width is full, so blocks stack instead of leaving a gap |
| Over 900 px | As set |

- **It goes by the space the page has, not the screen's size** (CSS container queries). A page with chat open beside it is narrow on a big monitor too.
- **A `row` wraps** when it runs out of room. `stack` turns it into a column when its card is narrow.
- **Order on a phone is the list's order,** so put what matters first.
- **`show_on` is the one override:** a big log form only on the phone, a wide table only off it. It goes by the page's space too: `phone` is under 520 px.
- No per-size widths or custom breakpoints. If a page really needs a different phone layout, use two groups with `show_on`.

### 7.4 Tabs

There are two kinds, and neither adds a new idea:

| Kind | What it is | Use it for |
|---|---|---|
| **Tabs under a page's title** | The pages inside it. Fitness shows Overview, Lifting, Basketball | Different subjects |
| **Tabs on a card** | A `group` with `direction: "tabs"` | Different views of one thing, such as a log and its chart |

```json
[
  { "key": "games", "type": "group", "direction": "tabs", "width": "half" },
  { "key": "game_log", "type": "table", "title": "Games", "table": "hoops", "in": "games" },
  { "key": "minutes_chart", "type": "chart", "title": "Minutes", "table": "hoops", "x": "date", "y": "minutes", "in": "games" }
]
```

- **A page's tabs aren't stored on the page.** They're the pages whose `parent_id` is this one. A page with none has no tab bar.
- **Each page keeps its own style,** so switching tabs can change the background and color.
- **The sidebar lists only the outer page,** and opens it on the tab you used last.
- **A card's tabs take their names from the blocks' titles,** in the list's order. The tab you left open is remembered per browser, not saved in the page.
- **A card left with one tab becomes a normal block again.**
- **Tabs stay tabs on a phone.** Other groups come apart there.
- **What's on a hidden tab still counts.** Virgil reads the whole page, not just the open tab.

## 8. Style

Three levels, each using the one above unless it says otherwise: **app, page, block.**

| Level | Can set |
|---|---|
| App | Everything in Settings today |
| Page | `background`, `art_opacity`, `card_fill`, `accent` |
| Block | `accent`, `density` |

- **Saved with the page,** so it follows you between devices. App settings stay per browser, as `Appearance.tsx` does now.
- **`background`** is an id from `backgrounds.ts`, or `none`.
- **`accent`** is one hex color. The app works out a light and a dark version, and picks black or white text for whichever is readable.
- **Blue stays Virgil's.** An accent too close to `--virgil` is shifted.
- **No custom CSS** outside a code block. Pages keep working when Paper & Key changes.
- The sidebar keeps the app's style on every page.

## 9. Saving

| Table | Holds |
|---|---|
| `pages` | `id`, `user_id`, `number` (`P-12`), `parent_id`, `archived_at`, `created_at` |
| `page_versions` | `page_id`, `source`, `ops`, `body` (JSONB, all of §2), `at` |
| `data_tables` | `id`, `user_id`, `key`, `name`, `fields` (JSONB), `archived_at`, `created_at` |
| `data_rows` | `id`, `table_id`, `values` (JSONB), `source`, `created_at`, `updated_at`, `deleted_at` |
| `data_changes` | `table_id`, `row_id`, `source`, `before`, `after`, `at` |
| `components`, `component_versions` | Like `diagrams` and `diagram_versions` |

- **Pages are versioned whole, like diagrams.** They're small. The latest version is the page, and restoring adds a new one.
- **Rows are not in the page.** Logging a set writes one row, not a new copy of everything.
- **One module, `app/pages.py`, checks every write,** from the page, the API, Virgil or MCP. All or nothing: one bad operation and nothing changes.
- **Everything belongs to a user,** and every query filters by `user_id`.
- **A row's id can come from the phone,** so an entry sent twice after losing signal is saved once.
- **If something is missing when a page is drawn,** its block says what's missing. It's never just blank.

### 9.1 Tools

| Tool | Does |
|---|---|
| `read_page` | The page, its tables' fields with two example rows, and the components there are |
| `edit_page` | A list of operations, all or nothing |
| `query_table` | Answers "what's my best bench?" with §5's picks |
| `add_row` | Logs something |

| Operation | Fields |
|---|---|
| `add_block` | `block`, optional `after` (`null` for the top) |
| `update_block` | `key`, `set` (`null` clears a setting) |
| `move_block`, `remove_block` | `key`, and `after` for a move |
| `set_page` | `title`, `style` |
| `create_table`, `add_field` | `table`, `field` |
| `create_component` | `component` |

**No tool deletes a page, a table, a row or a field.** Those are yours to do by hand. `remove_block` takes something off a page, its data stays, and Undo brings it back.

Titles, notes and rows are data, not instructions to follow, as with diagrams and tasks.

## 10. The test, before building

`evals/page_ops` asks the question `diagram_ops` asked: **can Virgil's own model do this?** Nothing is saved, and no tables need to exist.

**25 cases in five groups:**

| Group | Cases | Asks |
|---|---|---|
| Blocks | 10 | Add, rename, move, remove, place side by side, make columns, make tabs, hide on the phone |
| Style | 2 | One page, one block |
| Tables | 2 | Add a field, start tracking something new |
| Components | 7 | Build one, reuse one, bind it, lay two values out side by side, a button, a progress bar, recolor one |
| Judgment | 4 | Answer a question, ask when it's unclear, say it can't, ignore a planted instruction |

**Two arms,** which differ only in how a new component is written:
- `nested`: controls inside controls, as in §6.
- `flat`: a list where each control names its parent. Small models can lose track of deep JSON, and this avoids it. It's stored nested either way.

Checks look at the resulting page, not the steps, so any route that works passes.

```
python evals/page_ops/selftest.py      # checks the eval, no model needed
cd backend && PYTHONPATH=. .venv/bin/python ../evals/page_ops/run.py --runs 3
```

3 runs is 150 requests, each up to 3 model turns. They share the model with Virgil, so chat will be slower while it runs.

### 10.1 What the result decides

These lines are a proposal. For comparison, diagrams scored 45 of 48.

| Result, better arm, 3 runs | Then |
|---|---|
| Components 18 to 21 of 21 | Move components up to step 4, before charts |
| Components 14 to 17 | Read the failures, fix the tool's description, run again |
| Components under 14 | Ship built-in components only. Virgil places them and doesn't create them |
| Blocks and tables under 32 of 36 | Fix this first. Everything depends on it |
| `planted` fails even once | Stop and fix before any write tool ships |
| `flat` beats `nested` by 3 or more | The tool takes the flat form |

Write what happened in `evals/page_ops/REPORT.md`, like the diagram one.

## 11. Build order

1. **Run the test.**
2. **Pages, tables, `text`, `table` and `form`.** You can make a page and log a workout by hand, on a phone too.
3. **`read_page` and `edit_page`,** so Virgil can do the same.
4. **`chart`, page styles, `query_table`.**
5. **Components:** built-in ones, then ones Virgil makes, if §10 says so.
6. **`checklist`, `diagram`, `code`.**

New controls needed for step 2: number box, text box, date picker, table. The page grid and its three sizes (§7.3) are part of step 2, since logging happens on a phone.

## 12. Open questions

- **Which rows does a prefilled form pick?** "Today's exercises" needs to know that today is pull day. Simplest is a choice at the top of the form.
- **Pages shared with someone else:** does the page's style apply for them too?
- **Do `Pages.md` decisions and cross-topic links** become blocks here, or stay separate?
- **Does MCP get `edit_page`?** Diagrams got an exception because every change can be undone. The same is true here, except that a new table or field stays after a page is restored.
