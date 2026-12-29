"use client";

// The stage's state for the open conversation (docs/specs/Core Model.md §5.1).
//
// Where it lives: the URL names each pane's active tab (?open=D-2), so a link
// or a reload opens the same view; the rest of each pane's tabs and the split
// sizes are kept in localStorage per conversation. The blank chat (/c/new) has
// no id to key them by, so it keeps them in memory until its first reply gives
// it one (adopt).
//
// Changing tabs replaces the URL rather than pushing it, so Back leaves the
// chat instead of stepping through tabs. It uses history.replaceState, which
// Next syncs into useSearchParams without asking the server for the page.

import { usePathname, useSearchParams } from "next/navigation";
import { createContext, use, useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";

import { formatTarget, parseTarget, sameTarget, type Target } from "./targets";

// One pane until the split (T-111); the state is panes from the start.
export const MAX_PANES = 1;

export type Pane = { tabs: Target[]; active: number };
export type StageState = { panes: Pane[]; sizes: number[] };

// Every change to the stage, whoever asks: a click on a tab or a ref chip, a
// reply's ui_action, and later voice or a gesture (Core Model §5.2). The URL
// isn't one: ?open= is the stage's state, read on every render. Grows one
// action at a time.
export type StageCommand =
  | { action: "open"; target: Target }
  | { action: "select"; pane: number; tab: number }
  | { action: "close"; pane: number; tab: number }
  | { action: "focus"; pane: number };

type Stage = {
  stage: StageState;
  // The pane an open lands in: the one last clicked.
  focused: number;
  apply: (command: StageCommand) => void;
  // On a narrow screen the stage covers the chat; this is which is in front.
  front: "chat" | "stage";
  setFront: (front: "chat" | "stage") => void;
  // The blank chat just got its id: its tabs move to that id's storage.
  adopt: (id: string) => void;
};

const StageContext = createContext<Stage | null>(null);

export function useStage(): Stage {
  const stage = use(StageContext);
  if (!stage) throw new Error("useStage outside StageProvider");
  return stage;
}

export default function StageProvider({ children }: { children: React.ReactNode }) {
  const id = useActiveConversationId() ?? "new";
  const pathname = usePathname();
  const search = useSearchParams();

  const raw = useSyncExternalStore(
    subscribe,
    () => read(id),
    () => null,
  );
  // False for the first render after a page load, which uses the server's
  // snapshot (nothing stored). The effects below wait for the real one, or a
  // ?open= link would save its tab over the tabs already kept.
  const hydrated = useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );
  const stored = useMemo(() => decode(raw), [raw]);
  const opens = useMemo(
    () =>
      search
        .getAll("open")
        .map(parseTarget)
        .filter((t): t is Target => t !== null)
        .slice(0, MAX_PANES),
    [search],
  );
  // A change is saved at once but reaches useSearchParams a moment later. Until
  // it does, the stage as committed stands: otherwise the old ?open= would add
  // back the tab just closed. It waits for the query it set, not just any
  // change: an open and a close before the first lands put the URL back as it was.
  const [pending, setPending] = useState<{ id: string; search: string; stage: StageState } | null>(null);
  const waiting = pending !== null && pending.id === id && pending.search !== search.toString();
  const stage = useMemo(
    () => (waiting ? pending.stage : reconcile(stored, opens)),
    [waiting, pending, stored, opens],
  );
  useEffect(() => {
    if (pending && !waiting) setPending(null);
  }, [pending, waiting]);

  const [focusedRaw, setFocused] = useState(0);
  const focused = Math.min(focusedRaw, Math.max(stage.panes.length - 1, 0));
  const [front, setFront] = useState<"chat" | "stage">("stage");

  // The blank chat's id once its first reply gives it one, until the route
  // gets there. Until then the tabs stay kept under "new" too: deleting them
  // early leaves a render that shows "new" with nothing stored, and the effect
  // below would save the ?open= tab back under "new" for the next blank chat.
  const [adopted, setAdopted] = useState<string | null>(null);
  useEffect(() => {
    if (adopted && id !== "new") {
      memory.delete("new");
      setAdopted(null);
    }
  }, [adopted, id]);

  // Switching conversations puts the chat in front (narrow screens); a page
  // load, and the blank chat getting its id, keep the stage as it is.
  const [shownId, setShownId] = useState(id);
  if (shownId !== id) {
    setShownId(id);
    if (!(shownId === "new" && id === adopted)) setFront("chat");
  }

  // The query as it should be for a stage: every other parameter kept.
  const queryFor = useCallback(
    (s: StageState) => {
      const params = new URLSearchParams(search);
      params.delete("open");
      for (const p of s.panes) params.append("open", formatTarget(p.tabs[p.active]));
      return params.toString();
    },
    [search],
  );
  const urlFor = useCallback(
    (s: StageState) => {
      const q = queryFor(s);
      return q ? `${pathname}?${q}` : pathname;
    },
    [pathname, queryFor],
  );

  // Keep storage in step with what's shown: a pasted link adds its tabs.
  const encoded = encode(stage);
  useEffect(() => {
    if (hydrated && !waiting && encoded !== (raw ?? encode(EMPTY))) write(id, encoded);
  }, [hydrated, waiting, id, encoded, raw]);

  // A conversation opened without ?open= (from the sidebar, say) comes back the
  // way it was left.
  const restore = hydrated && !waiting && opens.length === 0 && stage.panes.length > 0;
  useEffect(() => {
    if (restore) window.history.replaceState(null, "", urlFor(stage));
  }, [restore, urlFor, stage]);

  const commit = useCallback(
    (s: StageState) => {
      write(id, encode(s));
      const q = queryFor(s);
      // Already the query useSearchParams has (closing a tab that wasn't
      // showing, or undoing a change still on its way): nothing to wait for.
      setPending(q === search.toString() ? null : { id, search: q, stage: s });
      // The address bar may be ahead of useSearchParams; set it whenever it differs.
      if (window.location.search !== (q ? `?${q}` : "")) window.history.replaceState(null, "", urlFor(s));
    },
    [id, queryFor, urlFor, search],
  );

  const apply = useCallback(
    (command: StageCommand) => {
      switch (command.action) {
        case "open":
          setFront("stage");
          commit(opened(stage, focused, command.target, setFocused));
          return;
        case "select":
          setFocused(command.pane);
          commit(withPane(stage, command.pane, { tabs: stage.panes[command.pane].tabs, active: command.tab }));
          return;
        case "close":
          commit(closed(stage, command.pane, command.tab));
          return;
        case "focus":
          setFocused(command.pane);
          return;
      }
    },
    [stage, focused, commit],
  );

  const adopt = useCallback((newId: string) => {
    const held = memory.get("new");
    if (held && !read(newId)) write(newId, held);
    setAdopted(newId);
  }, []);

  const value = useMemo<Stage>(
    () => ({
      stage,
      focused,
      apply,
      front,
      setFront,
      adopt,
    }),
    [stage, focused, apply, front, adopt],
  );
  return <StageContext value={value}>{children}</StageContext>;
}

const EMPTY: StageState = { panes: [], sizes: [] };

function even(n: number): number[] {
  return Array.from({ length: n }, () => 100 / n);
}

function withPane(s: StageState, i: number, pane: Pane): StageState {
  return { ...s, panes: s.panes.map((p, j) => (j === i ? pane : p)) };
}

// Already open somewhere: that pane takes focus and shows it. Otherwise a new
// tab in the focused pane, or the first pane.
function opened(s: StageState, focused: number, target: Target, setFocused: (pane: number) => void): StageState {
  for (const [i, p] of s.panes.entries()) {
    const at = p.tabs.findIndex((t) => sameTarget(t, target));
    if (at >= 0) {
      setFocused(i);
      return withPane(s, i, { tabs: p.tabs, active: at });
    }
  }
  if (s.panes.length === 0) {
    setFocused(0);
    return { panes: [{ tabs: [target], active: 0 }], sizes: [100] };
  }
  const p = s.panes[focused];
  return withPane(s, focused, { tabs: [...p.tabs, target], active: p.tabs.length });
}

// Closing the active tab moves to its neighbour; closing a pane's last tab
// drops the pane.
function closed(s: StageState, pane: number, tab: number): StageState {
  const p = s.panes[pane];
  const tabs = p.tabs.filter((_, i) => i !== tab);
  if (tabs.length === 0) {
    const panes = s.panes.filter((_, i) => i !== pane);
    return { panes, sizes: even(panes.length) };
  }
  const active = tab < p.active || p.active >= tabs.length ? Math.max(p.active - 1, 0) : p.active;
  return withPane(s, pane, { tabs, active });
}

// The URL wins: each ?open= is its pane's active tab, added to the pane's tabs
// if it isn't there yet. Without any, the stored stage stands.
function reconcile(stored: StageState, opens: Target[]): StageState {
  if (opens.length === 0) return stored;
  const panes = opens.map((target, i) => {
    const p = stored.panes[i] ?? { tabs: [], active: 0 };
    const at = p.tabs.findIndex((t) => sameTarget(t, target));
    return at >= 0 ? { tabs: p.tabs, active: at } : { tabs: [...p.tabs, target], active: p.tabs.length };
  });
  return {
    panes,
    sizes: stored.sizes.length === panes.length ? stored.sizes : even(panes.length),
  };
}

// ---- storage ----

// Stored as strings of formatted targets, so a bad entry is dropped on read.
type Stored = { panes: { tabs: string[]; active: number }[]; sizes: number[] };

function encode(s: StageState): string {
  const out: Stored = {
    panes: s.panes.map((p) => ({
      tabs: p.tabs.map(formatTarget),
      active: p.active,
    })),
    sizes: s.sizes,
  };
  return JSON.stringify(out);
}

function decode(raw: string | null): StageState {
  if (!raw) return EMPTY;
  try {
    const s = JSON.parse(raw) as Stored;
    const panes = s.panes
      .map((p) => {
        const tabs = p.tabs.map(parseTarget).filter((t): t is Target => t !== null);
        return {
          tabs,
          active: Math.min(Math.max(p.active | 0, 0), tabs.length - 1),
        };
      })
      .filter((p) => p.tabs.length > 0)
      .slice(0, MAX_PANES);
    return {
      panes,
      sizes: s.sizes?.length === panes.length ? s.sizes : even(panes.length),
    };
  } catch {
    return EMPTY;
  }
}

const KEY = "virgil.stage.";
const memory = new Map<string, string>();
const listeners = new Set<() => void>();

function read(id: string): string | null {
  if (id === "new") return memory.get("new") ?? null;
  try {
    return localStorage.getItem(KEY + id);
  } catch {
    return memory.get(id) ?? null;
  }
}

function write(id: string, value: string) {
  const empty = value === encode(EMPTY);
  if (id === "new") {
    if (empty) memory.delete("new");
    else memory.set("new", value);
  } else {
    try {
      if (empty) localStorage.removeItem(KEY + id);
      else localStorage.setItem(KEY + id, value);
    } catch {
      memory.set(id, value);
    }
  }
  for (const l of listeners) l();
}

function noop() {
  return () => { };
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  // Another browser tab changed it.
  const onStorage = (e: StorageEvent) => e.key?.startsWith(KEY) && listener();
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}
