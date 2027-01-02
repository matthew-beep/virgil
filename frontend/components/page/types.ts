// A page as data (docs/specs/Page Format.md). The same shapes app/pages.py
// checks: a page that passes the check is safe to draw with these types.

export type FieldKind = "choice" | "yes_no" | "number" | "text" | "date";

export type Field = {
  key: string;
  name: string;
  kind: FieldKind;
  options?: string[]; // choice
  unit?: string; // number
};

export type Table = { key: string; name: string; fields: Field[] };

export type Value = string | number | boolean | null;

// A row's values, by field key. Rows aren't in the page (§9).
export type Row = { id: string; values: Record<string, Value> };

export type Rows = Record<string, Row[]>;

export type Where = Record<string, Value> & { last_days?: number };

export type Pick = "latest" | "first" | "max" | "min" | "sum" | "average" | "count";

export type Binding = { bind: { table: string; field?: string; where?: Where; pick: Pick } };

// A name, or how many of the grid's 12 columns (§7.1).
export type Width = "third" | "half" | "two_thirds" | "full" | number;

const NAMED: Record<string, number> = { third: 4, half: 6, two_thirds: 8, full: 12 };

export function columns(width: Width | undefined): number {
  if (width === undefined) return 12;
  return typeof width === "number" ? width : NAMED[width];
}

type Common = {
  key: string;
  title?: string;
  density?: "compact" | "roomy";
  accent?: string;
  width?: Width;
  in?: string;
  show_on?: "all" | "phone" | "wide";
};

export type Block = Common &
  (
    | { type: "text"; text: string }
    | {
        type: "table";
        table: string;
        columns?: string[];
        limit?: number;
        sort?: { field: string; dir?: "asc" | "desc" };
        where?: Where;
      }
    | { type: "form"; table: string; prefill?: { table: string } }
    | { type: "checklist"; table: string; done: string; where?: Where }
    | { type: "chart"; table: string; x: string; y: string; where?: Where }
    | { type: "tasks" }
    | { type: "diagram" | "code" | "page"; ref: string }
    | { type: "component"; use: string; props?: Record<string, Value | Binding> }
    | { type: "group"; direction?: "column" | "row" | "tabs"; gap?: "none" | "sm" | "md" | "lg" }
  );

export type BlockOf<T extends Block["type"]> = Extract<Block, { type: T }>;

export type PageStyle = { background?: string; art_opacity?: number; card_fill?: string; accent?: string };

export type Page = { version: 1; title: string; style?: PageStyle; blocks: Block[] };
