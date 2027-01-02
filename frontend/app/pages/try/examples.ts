// Example pages for the /pages/try sandbox, each with its tables and some rows.
// The rows are made up and live only in the browser.

import type { Page, Row, Rows, Table, Value } from "@/components/page/types";

export type Example = { id: string; name: string; page: Page; tables: Table[]; rows: Rows };

let n = 0;
const rows = (fields: string[], list: Value[][]): Row[] =>
  list.map((values) => ({ id: `r${++n}`, values: Object.fromEntries(fields.map((f, i) => [f, values[i]])) }));

const LOG: Table = {
  key: "lifting_log",
  name: "Lifting log",
  fields: [
    { key: "date", name: "Date", kind: "date" },
    { key: "exercise", name: "Exercise", kind: "text" },
    { key: "weight", name: "Weight", kind: "number", unit: "lb" },
    { key: "reps", name: "Reps", kind: "number" },
  ],
};

const PLAN: Table = {
  key: "lifting_plan",
  name: "Plan",
  fields: [
    { key: "day", name: "Day", kind: "choice", options: ["Push", "Pull", "Legs"] },
    { key: "exercise", name: "Exercise", kind: "text" },
    { key: "sets", name: "Sets", kind: "text" },
  ],
};

const lifting: Example = {
  id: "lifting",
  name: "Lifting",
  tables: [LOG, PLAN],
  page: {
    version: 1,
    title: "Lifting",
    style: { accent: "#4CAF7A" },
    blocks: [
      { key: "left", type: "group", width: "third" },
      { key: "log_form", type: "form", title: "Log a set", table: "lifting_log", prefill: { table: "lifting_plan" }, in: "left" },
      { key: "pull_day", type: "table", title: "Pull day", table: "lifting_plan", columns: ["exercise", "sets"], where: { day: "Pull" }, in: "left" },
      { key: "bench_chart", type: "chart", title: "Bench press", table: "lifting_log", x: "date", y: "weight", where: { exercise: "Bench press" }, width: "two_thirds" },
      { key: "log_table", type: "table", title: "Log", table: "lifting_log", limit: 8 },
    ],
  },
  rows: {
    lifting_log: rows(["date", "exercise", "weight", "reps"], [
      ["2026-11-09", "Bench press", 155, 6],
      ["2026-11-16", "Bench press", 160, 6],
      ["2026-11-23", "Bench press", 160, 6],
      ["2026-11-30", "Bench press", 165, 6],
      ["2026-12-07", "Bench press", 170, 5],
      ["2026-12-14", "Bench press", 170, 6],
      ["2026-12-21", "Bench press", 175, 6],
      ["2026-12-23", "Lat pulldown", 130, 8],
      ["2026-12-23", "Barbell row", 150, 8],
      ["2026-12-26", "Squat", 225, 6],
      ["2026-12-28", "Bench press", 180, 6],
      ["2026-12-28", "Incline press", 60, 10],
    ]),
    lifting_plan: rows(["day", "exercise", "sets"], [
      ["Push", "Bench press", "4 × 6"],
      ["Push", "Incline press", "3 × 10"],
      ["Pull", "Lat pulldown", "4 × 8"],
      ["Pull", "Barbell row", "3 × 8"],
      ["Pull", "Face pull", "3 × 15"],
      ["Legs", "Squat", "4 × 6"],
      ["Legs", "Romanian deadlift", "3 × 8"],
    ]),
  },
};

const basketball: Example = {
  id: "basketball",
  name: "Basketball",
  tables: [
    {
      key: "hoops",
      name: "Basketball",
      fields: [
        { key: "date", name: "Date", kind: "date" },
        { key: "minutes", name: "Minutes", kind: "number", unit: "min" },
        { key: "felt", name: "Felt", kind: "choice", options: ["Good", "OK", "Rough"] },
      ],
    },
  ],
  page: {
    version: 1,
    title: "Basketball",
    style: { accent: "#E8863A" },
    blocks: [
      { key: "notes", type: "text", text: "Thursdays at the rec center. Keep legs light **the day before**." },
      { key: "log_form", type: "form", title: "Log a game", table: "hoops", width: "half" },
      { key: "games", type: "group", direction: "tabs", width: "half" },
      { key: "game_log", type: "table", title: "Games", table: "hoops", in: "games" },
      { key: "minutes_chart", type: "chart", title: "Minutes", table: "hoops", x: "date", y: "minutes", in: "games" },
    ],
  },
  rows: {
    hoops: rows(["date", "minutes", "felt"], [
      ["2026-11-14", 45, "OK"],
      ["2026-11-21", 50, "Rough"],
      ["2026-11-28", 65, "OK"],
      ["2026-12-05", 70, "OK"],
      ["2026-12-12", 90, "Good"],
      ["2026-12-17", 60, "Rough"],
      ["2026-12-24", 75, "Good"],
    ]),
  },
};

const groceries: Example = {
  id: "groceries",
  name: "Groceries",
  tables: [
    {
      key: "groceries",
      name: "Groceries",
      fields: [
        { key: "item", name: "Item", kind: "text" },
        { key: "store", name: "Store", kind: "choice", options: ["Costco", "Trader Joe’s", "Safeway", "H Mart"] },
        { key: "got", name: "Got it", kind: "yes_no" },
      ],
    },
  ],
  page: {
    version: 1,
    title: "Groceries",
    blocks: [
      { key: "list", type: "table", title: "To buy", table: "groceries", sort: { field: "store" } },
      { key: "add", type: "form", title: "Add something", table: "groceries", show_on: "phone" },
    ],
  },
  rows: {
    groceries: rows(["item", "store", "got"], [
      ["Rice", "H Mart", false],
      ["Eggs", "Costco", false],
      ["Scallions", "H Mart", true],
      ["Coffee", "Trader Joe’s", false],
    ]),
  },
};

const empty: Example = {
  id: "empty",
  name: "Empty",
  tables: [],
  page: { version: 1, title: "Untitled", blocks: [] },
  rows: {},
};

export const EXAMPLES: Example[] = [lifting, basketball, groceries, empty];
