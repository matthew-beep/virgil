"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  streamPlayground,
  type PlaygroundDoneEvent,
  type PlaygroundStepEvent,
} from "@/lib/api";

import { useApi } from "./ApiProvider";

export type PlaygroundTurn = {
  id: number;
  prompt: string;
  isFix: boolean;
  thinking: string;
  steps: PlaygroundStepEvent[];
  summary: string;
  done: PlaygroundDoneEvent | null;
  error: string | null;
  startedAt: number;
};

export type RunPlaygroundOptions = {
  prompt?: string;
  think: boolean;
  fixError?: string;
};

// Stateless multi-file playground session driven by coding_agent.
// Holds turns, virtual files, edited line highlights, and stream lifecycle.
export function usePlayground(opts?: { onFileEdited?: (path: string) => void }) {
  const api = useApi();
  const [turns, setTurns] = useState<PlaygroundTurn[]>([]);
  const [files, setFiles] = useState<Record<string, string>>({});
  const [bundle, setBundle] = useState<string | null>(null);
  const [editedLines, setEditedLines] = useState<Record<string, number[]>>({});
  const [running, setRunning] = useState(false);

  const filesRef = useRef(files);
  filesRef.current = files;
  const runningRef = useRef(running);
  runningRef.current = running;
  const onFileEditedRef = useRef(opts?.onFileEdited);
  onFileEditedRef.current = opts?.onFileEdited;

  const abortRef = useRef<AbortController | null>(null);
  const turnSeqRef = useRef(1);

  // Abort any in-flight stream on unmount.
  useEffect(() => () => abortRef.current?.abort(), []);

  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setTurns([]);
    setFiles({});
    setBundle(null);
    setEditedLines({});
  }, []);

  const run = useCallback(
    async ({ prompt, think, fixError }: RunPlaygroundOptions): Promise<boolean> => {
      const text = fixError ? `Fix runtime error: ${fixError}` : (prompt ?? "").trim();
      if ((!text && !fixError) || runningRef.current) return false;

      const turnId = turnSeqRef.current++;
      const newTurn: PlaygroundTurn = {
        id: turnId,
        prompt: text,
        isFix: !!fixError,
        thinking: "",
        steps: [],
        summary: "",
        done: null,
        error: null,
        startedAt: Date.now(),
      };

      const controller = new AbortController();
      abortRef.current = controller;
      setRunning(true);
      setTurns((prev) => [...prev, newTurn]);

      const updateTurn = (fn: (t: PlaygroundTurn) => PlaygroundTurn) =>
        setTurns((prev) => prev.map((t) => (t.id === turnId ? fn(t) : t)));

      try {
        for await (const event of streamPlayground(
          api,
          {
            prompt: fixError ? "" : text,
            think,
            files: filesRef.current,
            fix_error: fixError,
          },
          controller.signal,
        )) {
          if (event.type === "thinking") {
            updateTurn((t) => ({ ...t, thinking: t.thinking + (t.thinking ? "\n\n" : "") + event.content }));
          } else if (event.type === "step") {
            updateTurn((t) => ({ ...t, steps: [...t.steps, event] }));
          } else if (event.type === "file_sync") {
            setFiles(event.files);
            setEditedLines(event.edited_lines);
            const edited = Object.keys(event.edited_lines);
            if (edited.length > 0) onFileEditedRef.current?.(edited[edited.length - 1]);
          } else if (event.type === "summary") {
            updateTurn((t) => ({ ...t, summary: event.text }));
          } else if (event.type === "done") {
            setFiles(event.files);
            setBundle(event.bundle ?? null);
            setEditedLines(event.edited_lines);
            updateTurn((t) => ({ ...t, done: event }));
          } else if (event.type === "error") {
            updateTurn((t) => ({ ...t, error: event.message }));
          }
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          updateTurn((t) => ({ ...t, error: err instanceof Error ? err.message : String(err) }));
        }
      } finally {
        setRunning(false);
        abortRef.current = null;
      }

      return true;
    },
    [api],
  );

  return { turns, files, bundle, editedLines, running, run, stop, reset };
}
