"use client";

// Edit mode for a drawn page: drag a top-level block's right edge to resize
// it on the 12-column grid (§7.1). While dragging, only this context changes;
// letting go hands the new width to onResize, which writes it into the page.

import { createContext, useContext, useState, type PointerEvent } from "react";

const COLUMNS = 12;

type Drag = { key: string; span: number };

type Edit = {
  drag: Drag | null;
  setDrag: (d: Drag | null) => void;
  onResize: (key: string, span: number) => void;
};

const EditContext = createContext<Edit | null>(null);

export function EditLayer({ onResize, children }: { onResize?: (key: string, span: number) => void; children: React.ReactNode }) {
  const [drag, setDrag] = useState<Drag | null>(null);
  if (!onResize) return <>{children}</>;
  return <EditContext.Provider value={{ drag, setDrag, onResize }}>{children}</EditContext.Provider>;
}

export const useEditing = () => useContext(EditContext) !== null;

// The span to draw: the one being dragged to, else the page's own.
export function useSpan(key: string, span: number): number {
  const edit = useContext(EditContext);
  return edit?.drag?.key === key ? edit.drag.span : span;
}

// The 12 columns, drawn behind the blocks while editing. Absolutely placed,
// so it takes no cell of the grid.
export function Guides() {
  if (!useEditing()) return null;
  return (
    <div className="page-guides" aria-hidden>
      {Array.from({ length: COLUMNS }, (_, i) => (
        <span key={i} />
      ))}
    </div>
  );
}

export function ResizeHandle({ blockKey, span }: { blockKey: string; span: number }) {
  const edit = useContext(EditContext);
  if (!edit) return null;
  const dragging = edit.drag?.key === blockKey;

  // Columns from the pointer's x. Measured on screen, so it holds when the
  // sandbox has scaled the page down.
  function spanAt(e: PointerEvent<HTMLElement>): number {
    const item = e.currentTarget.parentElement!;
    const grid = item.parentElement!;
    const box = grid.getBoundingClientRect();
    const scale = box.width / grid.offsetWidth || 1;
    const gap = parseFloat(getComputedStyle(grid).columnGap || "0") * scale;
    const column = (box.width - gap * (COLUMNS - 1)) / COLUMNS;
    const width = e.clientX - item.getBoundingClientRect().left;
    return Math.min(COLUMNS, Math.max(1, Math.round((width + gap) / (column + gap))));
  }

  return (
    <>
      <span
        className="page-resize"
        role="separator"
        aria-orientation="vertical"
        aria-label={`Resize ${blockKey}, ${span} of ${COLUMNS} columns`}
        aria-valuemin={1}
        aria-valuemax={COLUMNS}
        aria-valuenow={span}
        tabIndex={0}
        data-dragging={dragging || undefined}
        onPointerDown={(e) => {
          e.preventDefault();
          e.currentTarget.setPointerCapture(e.pointerId);
          edit.setDrag({ key: blockKey, span });
        }}
        onPointerMove={(e) => {
          if (!dragging) return;
          const next = spanAt(e);
          if (next !== edit.drag!.span) edit.setDrag({ key: blockKey, span: next });
        }}
        onPointerUp={() => {
          if (!dragging) return;
          const done = edit.drag!.span;
          edit.setDrag(null);
          edit.onResize(blockKey, done);
        }}
        onPointerCancel={() => edit.setDrag(null)}
        // Arrow keys, so it can be done without a mouse.
        onKeyDown={(e) => {
          const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
          if (!step) return;
          e.preventDefault();
          const next = Math.min(COLUMNS, Math.max(1, span + step));
          if (next !== span) edit.onResize(blockKey, next);
        }}
      />
      <span className="page-span-badge" data-dragging={dragging || undefined}>
        {span} of {COLUMNS}
      </span>
    </>
  );
}
