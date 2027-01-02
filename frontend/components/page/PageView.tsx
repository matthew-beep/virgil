"use client";

// Draws a page from its JSON (docs/specs/Page Format.md). Draw only a page
// that passed app/pages.py's check: the types here assume it did.
//
// Layout is §7: blocks fill a 12-column grid in the list's order, a group is
// a column (or row, or tabs) of the blocks that point at it with `in`, and the
// grid goes by the space the page has (container queries in Page.css).

import { Component, useState, type CSSProperties, type ReactNode } from "react";

import Card from "@/components/ui/Card";
import { Tab, TabIndicator, TabList, Tabs } from "@/components/ui/Tabs";

import { EditLayer, Guides, ResizeHandle, useEditing, useSpan } from "./edit";
import { ChartBlock, FormBlock, NotDrawnYet, TableBlock, TextBlock, type AddRow } from "./blocks";
import { columns, type Block, type BlockOf, type Page, type Rows, type Table } from "./types";

import "./Page.css";

export type PageViewProps = {
  page: Page;
  tables: Table[];
  rows: Rows;
  addRow: AddRow;
};

type Ctx = Omit<PageViewProps, "page">;

// With onResize, the page is in edit mode: blocks at the top level get a handle
// to drag, and what's inside them stops taking clicks.
export default function PageView({ onResize, ...props }: PageViewProps & { onResize?: (key: string, span: number) => void }) {
  return (
    <EditLayer onResize={onResize}>
      <PageBody {...props} />
    </EditLayer>
  );
}

function PageBody({ page, tables, rows, addRow }: PageViewProps) {
  const editing = useEditing();
  const style = (page.style?.accent ? { "--page-accent": page.style.accent } : {}) as CSSProperties;
  const top = page.blocks.filter((b) => !b.in);
  const inside = (group: string) => page.blocks.filter((b) => b.in === group);
  const ctx = { tables, rows, addRow };
  const draw = (b: Block) => <BlockCard key={b.key} block={b} {...ctx} />;
  const drawTop = (b: Block) => <BlockCard key={b.key} block={b} top {...ctx} />;
  const body = (b: Block) => (
    <BlockBoundary key={b.key} type={b.type}>
      <BlockBody block={b} {...ctx} />
    </BlockBoundary>
  );

  return (
    <div className="page" style={style} data-editing={editing || undefined}>
      <h1 className="page-title">{page.title}</h1>
      {page.blocks.length === 0 ? (
        <p className="page-empty page-blank">An empty page. Add a block to start.</p>
      ) : (
        <div className="page-space">
          <div className="page-grid">
            <Guides />
            {top.map((b) =>
              b.type === "group" ? (
                <Group key={b.key} group={b} blocks={inside(b.key)} draw={draw} body={body} />
              ) : (
                drawTop(b)
              ),
            )}
          </div>
        </div>
      )}
    </div>
  );
}

type Draw = (b: Block) => ReactNode;

function Group({ group, blocks, draw, body }: { group: BlockOf<"group">; blocks: Block[]; draw: Draw; body: Draw }) {
  const direction = group.direction ?? "column";
  const cols = useSpan(group.key, columns(group.width));
  if (direction === "tabs" && blocks.length > 1) return <TabsGroup group={group} blocks={blocks} body={body} />;
  // A card left with one tab is a normal block again (§7.4).
  const dir = direction === "tabs" ? "column" : direction;
  return (
    <div className="page-group" data-span={cols} data-show={group.show_on ?? "all"} data-dir={dir} data-gap={group.gap ?? "md"}>
      {blocks.length ? blocks.map(draw) : <p className="page-empty">An empty group.</p>}
      <ResizeHandle blockKey={group.key} span={cols} />
    </div>
  );
}

// A card's tabs take their names from the blocks' titles, in order (§7.4).
// Which one is open isn't saved in the page.
function TabsGroup({ group, blocks, body }: { group: BlockOf<"group">; blocks: Block[]; body: Draw }) {
  const [open, setOpen] = useState(blocks[0].key);
  const current = blocks.find((b) => b.key === open) ?? blocks[0];
  const cols = useSpan(group.key, columns(group.width));
  return (
    <Card className="page-block page-tabs" data-span={cols} data-show={group.show_on ?? "all"}>
      <Tabs value={current.key} onValueChange={(v) => setOpen(String(v))}>
        <TabList className="page-tab-list">
          {blocks.map((b) => (
            <Tab key={b.key} value={b.key}>
              {b.title || b.key}
            </Tab>
          ))}
          <TabIndicator />
        </TabList>
      </Tabs>
      <div className="page-tab-body">{body(current)}</div>
      <ResizeHandle blockKey={group.key} span={cols} />
    </Card>
  );
}

// The grid reads a block's columns from data-span (Page.css); the narrow sizes
// key off it too, so the number is the one thing CSS needs.
function BlockCard({ block, top, tables, rows, addRow }: { block: Block; top?: boolean } & Ctx) {
  const cols = useSpan(block.key, columns(block.width));
  const style = (block.accent ? { "--page-accent": block.accent } : {}) as CSSProperties;
  return (
    <Card
      className="page-block"
      data-type={block.type}
      data-span={cols}
      data-show={block.show_on ?? "all"}
      data-density={block.density ?? "normal"}
      style={style}
    >
      {block.title && <h2 className="page-block-title">{block.title}</h2>}
      <BlockBoundary type={block.type}>
        <BlockBody block={block} tables={tables} rows={rows} addRow={addRow} />
      </BlockBoundary>
      {top && <ResizeHandle blockKey={block.key} span={cols} />}
    </Card>
  );
}

function BlockBody({ block, tables, rows, addRow }: { block: Block } & Ctx) {
  const table = "table" in block ? tables.find((t) => t.key === block.table) : undefined;
  if ("table" in block && !table) return <p className="page-empty">No table called “{block.table}”.</p>;
  switch (block.type) {
    case "text":
      return <TextBlock block={block} />;
    case "table":
      return <TableBlock block={block} table={table!} rows={rows[table!.key] ?? []} addRow={addRow} />;
    case "form":
      return <FormBlock block={block} table={table!} all={rows} tables={tables} addRow={addRow} />;
    case "chart":
      return <ChartBlock block={block} table={table!} rows={rows[table!.key] ?? []} />;
    default:
      return <NotDrawnYet type={block.type} />;
  }
}

// One block failing to draw shouldn't take the page with it (§9: never blank).
class BlockBoundary extends Component<{ type: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) return <p className="page-empty">This {this.props.type} block couldn’t be drawn.</p>;
    return this.props.children;
  }
}
