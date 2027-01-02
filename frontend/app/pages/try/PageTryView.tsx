"use client";

// The page sandbox (docs/specs/Page Format.md): write a page as JSON on the
// left and see it drawn on the right. Each change is checked by app/pages.py,
// the rules saving will use, and the preview shows the last version that
// passed. Nothing is saved: rows added with a form live in this tab only.

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import PageView from "@/components/page/PageView";
import type { Page, Row, Rows, Table, Value, Width } from "@/components/page/types";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import ScreenHeader from "@/components/ui/ScreenHeader";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { useApi } from "@/hooks/ApiProvider";
import { checkPage, errorText } from "@/lib/api";

import { EXAMPLES, type Example } from "./examples";
import "./PageTry.css";

type Doc = { page: Page; tables: Table[] };
type Size = "wide" | "narrow" | "phone";

const SIZES = [
  { value: "wide" as const, label: "Wide" },
  { value: "narrow" as const, label: "Beside a chat" },
  { value: "phone" as const, label: "Phone" },
];

// The space each size gives the page, in px. The page is laid out at that
// width and then shrunk to fit the preview, so its layout matches §7.3 even
// when the preview column is narrower than that.
const WIDTHS: Record<Size, number> = { wide: 1200, narrow: 720, phone: 390 };

const NAMES: Record<number, Width> = { 4: "third", 6: "half", 8: "two_thirds" };

// Only what you'd write: the page and its tables. Rows aren't in a page (§9).
const show = ({ page, tables }: Doc) => JSON.stringify({ page, tables }, null, 2);

export default function PageTryView() {
  const api = useApi();
  const [example, setExample] = useState<Example>(EXAMPLES[0]);
  const [text, setText] = useState(() => show(EXAMPLES[0]));
  const [good, setGood] = useState<Doc>({ page: EXAMPLES[0].page, tables: EXAMPLES[0].tables });
  const [rows, setRows] = useState<Rows>(EXAMPLES[0].rows);
  const [errors, setErrors] = useState<string[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [size, setSize] = useState<Size>("wide");
  const [editing, setEditing] = useState(true);
  // Edit mode only on Wide: narrower, the stacking rules set the widths (§7.3).
  const [layout, setLayout] = useState(false);
  const shown: Size = layout ? "wide" : size;

  const parsed = useMemo(() => {
    try {
      return { doc: JSON.parse(text) as unknown, error: null };
    } catch (e) {
      return { doc: null, error: (e as Error).message };
    }
  }, [text]);

  // Check each change once typing pauses. A newer change cancels an older check.
  useEffect(() => {
    if (parsed.error) return;
    const doc = parsed.doc as Partial<Doc> | null;
    const tables = Array.isArray(doc?.tables) ? doc.tables : [];
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setChecking(true);
      checkPage(api, doc?.page, tables, controller.signal)
        .then((result) => {
          setProblem(null);
          setErrors(result.errors);
          if (result.ok) setGood({ page: doc!.page as Page, tables: tables as Table[] });
        })
        .catch((e: Error) => {
          if (e.name !== "AbortError") setProblem(`Couldn’t check the page: ${errorText(e)}`);
        })
        .finally(() => setChecking(false));
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, parsed]);

  function load(next: Example) {
    setExample(next);
    setText(show(next));
    setGood({ page: next.page, tables: next.tables });
    setRows(next.rows);
    setErrors([]);
  }

  // A drag ends here: write the block's new width into the JSON, as a name
  // when one fits (§7.1). The check then runs on it like on any other change.
  function resize(key: string, span: number) {
    if (parsed.error) return;
    const doc = structuredClone(parsed.doc) as Doc;
    const block = doc.page?.blocks?.find((b) => b.key === key);
    if (!block) return;
    if (span === 12) delete block.width;
    else block.width = NAMES[span] ?? span;
    setText(JSON.stringify(doc, null, 2));
  }

  function addRow(table: string, values: Record<string, Value>) {
    const row: Row = { id: crypto.randomUUID(), values };
    setRows((r) => ({ ...r, [table]: [...(r[table] ?? []), row] }));
  }

  const status = parsed.error
    ? `Not JSON yet: ${parsed.error}`
    : problem
      ? problem
      : errors.length
        ? `${errors.length === 1 ? "1 problem" : `${errors.length} problems`}. The preview shows the last version that passed.`
        : checking
          ? "Checking…"
          : "Passes the check.";
  const bad = !!parsed.error || !!problem || errors.length > 0;

  return (
    <div className="stage scrolls page-try">
      <ScreenHeader
        title="Page sandbox"
        subtitle="Write a page as JSON, and it’s drawn as you type. Nothing is saved."
        actions={
          <SegmentedControl
            aria-label="Example"
            options={EXAMPLES.map((e) => ({ value: e.id, label: e.name }))}
            value={example.id}
            onChange={(id) => load(EXAMPLES.find((e) => e.id === id)!)}
          />
        }
      />

      <div className="page-try-split" data-editing={editing || undefined}>
        <Card className="page-try-editor" hidden={!editing}>
          <div className="page-try-bar">
            <label className="page-try-label" htmlFor="page-json">
              Page and tables
            </label>
            <Button size="sm" variant="ghost" disabled={!!parsed.error} onClick={() => setText(JSON.stringify(parsed.doc, null, 2))}>
              Tidy
            </Button>
            <Button size="sm" variant="ghost" onClick={() => load(example)}>
              Reset
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              Hide
            </Button>
          </div>
          <textarea
            id="page-json"
            className="page-try-json"
            value={text}
            spellCheck={false}
            autoCapitalize="off"
            autoCorrect="off"
            onChange={(e) => setText(e.target.value)}
            aria-describedby="page-check"
          />
          <div id="page-check" className={bad ? "page-try-status bad" : "page-try-status"} role="status">
            <p className="page-try-summary">{status}</p>
            {!parsed.error && errors.length > 0 && (
              <ul className="page-try-errors">
                {errors.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            )}
          </div>
        </Card>

        <div className="page-try-preview">
          <div className="page-try-bar">
            {!editing && (
              <Button size="sm" onClick={() => setEditing(true)}>
                Show JSON
              </Button>
            )}
            {!layout && <SegmentedControl aria-label="Space for the page" size="sm" options={SIZES} value={size} onChange={setSize} />}
            <Button size="sm" variant={layout ? "primary" : "default"} aria-pressed={layout} onClick={() => setLayout((l) => !l)}>
              {layout ? "Done" : "Edit layout"}
            </Button>
            {/* With the JSON hidden, still say when the latest change didn't pass. */}
            {!editing && bad && <p className="page-try-status bad page-try-summary">{status}</p>}
          </div>
          <Frame width={WIDTHS[shown]}>
            <PageView page={good.page} tables={good.tables} rows={rows} addRow={addRow} onResize={layout ? resize : undefined} />
          </Frame>
        </div>
      </div>
    </div>
  );
}

// Lays its children out at `width` and scales them down to fit the space
// there is. Container queries go by the layout width, not the scaled one.
function Frame({ width, children }: { width: number; children: ReactNode }) {
  const outer = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState({ scale: 1, height: 0 });

  useEffect(() => {
    const measure = () => {
      if (!outer.current || !inner.current) return;
      const scale = Math.min(1, outer.current.clientWidth / width);
      setFit({ scale, height: inner.current.offsetHeight * scale });
    };
    measure();
    const observer = new ResizeObserver(measure);
    if (outer.current) observer.observe(outer.current);
    if (inner.current) observer.observe(inner.current);
    return () => observer.disconnect();
  }, [width]);

  return (
    <div className="page-try-frame">
      <p className="page-try-width">
        {width}px{fit.scale < 1 ? `, shown at ${Math.round(fit.scale * 100)}%` : ""}
      </p>
      <div className="page-try-clip" ref={outer} style={{ height: fit.height || undefined }}>
        <div className="page-try-page" ref={inner} style={{ width, transform: `scale(${fit.scale})` }}>
          {children}
        </div>
      </div>
    </div>
  );
}
