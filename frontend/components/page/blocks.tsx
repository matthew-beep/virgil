"use client";

// The blocks the sandbox can draw (Page Format §3): text, table, form, chart.
// The rest say they're not drawn yet, never just blank (§9).

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import Button from "@/components/ui/Button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/Select";

import FieldInput from "./FieldInput";
import { formatValue, isoDay, matches, newestFirst, sortRows } from "./rows";
import type { BlockOf, Field, Row, Rows, Table, Value } from "./types";

export type AddRow = (table: string, values: Record<string, Value>) => void;

export function TextBlock({ block }: { block: BlockOf<"text"> }) {
  return (
    <div className="md page-text">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{block.text}</ReactMarkdown>
    </div>
  );
}

export function TableBlock({
  block,
  table,
  rows,
  addRow,
}: {
  block: BlockOf<"table">;
  table: Table;
  rows: Row[];
  addRow: AddRow;
}) {
  const [adding, setAdding] = useState(false);
  const columns = block.columns
    ? block.columns.map((k) => table.fields.find((f) => f.key === k)!).filter(Boolean)
    : table.fields;
  let shown = rows.filter((r) => matches(r, block.where, table));
  shown = block.sort ? sortRows(shown, block.sort.field, block.sort.dir) : newestFirst(shown, table);
  const more = block.limit && shown.length > block.limit ? shown.length - block.limit : 0;
  if (block.limit) shown = shown.slice(0, block.limit);

  return (
    <div className="page-table-block">
      {shown.length ? (
        <div className="page-table-scroll">
          <table className="page-table">
            <thead>
              <tr>
                {columns.map((f) => (
                  <th key={f.key} className={f.kind === "number" ? "num" : undefined}>
                    {f.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id}>
                  {columns.map((f) => (
                    <td key={f.key} className={f.kind === "number" ? "num" : undefined}>
                      {formatValue(r.values[f.key], f)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="page-empty">No rows yet.</p>
      )}
      {more > 0 && <p className="page-more meta">{more} more not shown</p>}
      {adding ? (
        <RowEditor
          table={table}
          onSave={(values) => {
            addRow(table.key, values);
            setAdding(false);
          }}
          onCancel={() => setAdding(false)}
        />
      ) : (
        // A table always has Add a row (§3).
        <Button size="sm" variant="ghost" className="page-add-row" onClick={() => setAdding(true)}>
          Add a row
        </Button>
      )}
    </div>
  );
}

export function FormBlock({
  block,
  table,
  all,
  tables,
  addRow,
}: {
  block: BlockOf<"form">;
  table: Table;
  all: Rows;
  tables: Table[];
  addRow: AddRow;
}) {
  const from = block.prefill ? tables.find((t) => t.key === block.prefill!.table) : undefined;
  return (
    <RowEditor
      table={table}
      prefill={from ? { table: from, rows: all[from.key] ?? [] } : undefined}
      onSave={(values) => addRow(table.key, values)}
      keepAfterSave
    />
  );
}

// A row's fields and Save. A form always has Save (§3). After a save the form
// keeps its values, since the next set is usually the same exercise.
function RowEditor({
  table,
  prefill,
  onSave,
  onCancel,
  keepAfterSave = false,
}: {
  table: Table;
  prefill?: { table: Table; rows: Row[] };
  onSave: (values: Record<string, Value>) => void;
  onCancel?: () => void;
  keepAfterSave?: boolean;
}) {
  const start = () => Object.fromEntries(table.fields.map((f) => [f.key, initial(f)]));
  const [values, setValues] = useState<Record<string, Value>>(start);
  const [from, setFrom] = useState<string | null>(null);
  const [saved, setSaved] = useState(0);
  const filled = table.fields.some((f) => f.kind !== "date" && values[f.key] != null && values[f.key] !== "");

  function startFrom(id: string | null) {
    setFrom(id);
    const row = prefill?.rows.find((r) => r.id === id);
    if (!row) return;
    // Copy across the fields both tables have, by key.
    const shared = Object.fromEntries(
      table.fields.filter((f) => f.key in row.values && f.kind !== "date").map((f) => [f.key, row.values[f.key]]),
    );
    setValues((v) => ({ ...v, ...shared }));
  }

  return (
    <form
      className="page-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!filled) return;
        onSave(values);
        setSaved((n) => n + 1);
        if (!keepAfterSave) setValues(start());
      }}
    >
      {prefill && (
        <div className="field">
          <span className="field-label">Start from {prefill.table.name.toLowerCase()}</span>
          <Select value={from} onValueChange={(v) => startFrom(v == null ? null : String(v))}>
            <SelectTrigger className="field-select" aria-label={`Start from ${prefill.table.name}`}>
              <SelectValue>
                {(v) => {
                  const row = prefill.rows.find((r) => r.id === v);
                  return row ? describe(row, prefill.table) : "Choose";
                }}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {prefill.rows.map((r) => (
                <SelectItem key={r.id} value={r.id}>
                  {describe(r, prefill.table)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      <div className="page-form-fields">
        {table.fields.map((f) => (
          <FieldInput key={f.key} field={f} value={values[f.key]} onChange={(v) => setValues((s) => ({ ...s, [f.key]: v }))} />
        ))}
      </div>
      <div className="page-form-actions">
        <Button type="submit" variant="primary" disabled={!filled}>
          Save
        </Button>
        {onCancel && (
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
        {saved > 0 && keepAfterSave && (
          <span className="page-saved meta" role="status">
            Saved {saved === 1 ? "1 row" : `${saved} rows`}
          </span>
        )}
      </div>
    </form>
  );
}

function initial(f: Field): Value {
  if (f.kind === "date") return isoDay();
  if (f.kind === "choice") return f.options?.[0] ?? null;
  if (f.kind === "yes_no") return false;
  return null;
}

// A plan row as one line: its text and choice values.
function describe(row: Row, table: Table): string {
  return table.fields
    .filter((f) => f.kind === "text" || f.kind === "choice")
    .map((f) => row.values[f.key])
    .filter((v) => v != null && v !== "")
    .join(" · ");
}

export function ChartBlock({ block, table, rows }: { block: BlockOf<"chart">; table: Table; rows: Row[] }) {
  const x = table.fields.find((f) => f.key === block.x)!;
  const y = table.fields.find((f) => f.key === block.y)!;
  const points = sortRows(
    rows.filter((r) => matches(r, block.where, table) && typeof r.values[y.key] === "number"),
    x.key,
    "asc",
  ).map((r) => ({ x: r.values[x.key], y: r.values[y.key] as number }));

  if (points.length < 2) {
    return <p className="page-empty">{points.length ? "One so far. Log another to see a line." : "Nothing to chart yet."}</p>;
  }
  const last = points[points.length - 1];
  return (
    <div className="page-chart">
      <p className="page-chart-now">
        <span className="page-chart-value">{formatValue(last.y, y)}</span>
        <span className="meta"> {formatValue(last.x as Value, x).toLowerCase() === "today" ? "today" : `on ${formatValue(last.x as Value, x)}`}</span>
      </p>
      <div className="page-chart-box">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
            <CartesianGrid vertical={false} className="page-chart-grid" />
            <XAxis dataKey="x" tickFormatter={(v) => formatValue(v, x)} tickLine={false} axisLine={false} minTickGap={24} />
            <YAxis dataKey="y" tickLine={false} axisLine={false} width={48} domain={["auto", "auto"]} />
            <Tooltip
              cursor={false}
              labelFormatter={(v) => formatValue(v as Value, x)}
              formatter={(v) => [formatValue(v as Value, y), y.name]}
              wrapperClassName="page-chart-tip"
            />
            <Line type="monotone" dataKey="y" className="page-chart-line" dot={{ r: 3 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function NotDrawnYet({ type }: { type: string }) {
  return <p className="page-empty">A {type} block isn’t drawn in the sandbox yet.</p>;
}
