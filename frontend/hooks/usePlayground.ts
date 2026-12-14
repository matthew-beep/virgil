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

// Steps that end one model reply: the next code_delta starts a new one.
const MODEL_STEPS = new Set(["generate", "continue", "repair"]);

// A stateless Playground session: turns, the files, and the last checked result.
// The server builds and runs every version before it answers (generate -> build
// -> run -> repair); `bundle` is that checked build, and `problem` says why there
// isn't one.
export function usePlayground(opts?: { onFileEdited?: (path: string) => void }) {
  const api = useApi();
  const [turns, setTurns] = useState<PlaygroundTurn[]>([]);
  const [files, setFiles] = useState<Record<string, string>>({});
  const [bundle, setBundle] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [editedLines, setEditedLines] = useState<Record<string, number[]>>({});
  const [running, setRunning] = useState(false);
  // The model's reply as it streams (the current one only), for a live view.
  const [liveReply, setLiveReply] = useState("");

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
    setProblem(null);
    setEditedLines({});
    setLiveReply("");
  }, []);

  const run = useCallback(
    async ({ prompt, think, fixError }: RunPlaygroundOptions): Promise<boolean> => {
      const text = fixError ? `Fix: ${fixError}` : (prompt ?? "").trim();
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
      setLiveReply("");
      setTurns((prev) => [...prev, newTurn]);

      const updateTurn = (fn: (t: PlaygroundTurn) => PlaygroundTurn) =>
        setTurns((prev) => prev.map((t) => (t.id === turnId ? fn(t) : t)));

      let newReply = false;
      let filesChanged = false;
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
            updateTurn((t) => ({ ...t, thinking: t.thinking + event.content }));
          } else if (event.type === "code_delta") {
            const delta = event.text;
            if (newReply) {
              newReply = false;
              setLiveReply(delta);
            } else {
              setLiveReply((r) => r + delta);
            }
          } else if (event.type === "step") {
            if (MODEL_STEPS.has(event.op)) newReply = true;
            updateTurn((t) => ({ ...t, steps: [...t.steps, event] }));
          } else if (event.type === "file_sync") {
            filesChanged = true;
            setFiles(event.files);
            setEditedLines(event.edited_lines);
            const edited = Object.keys(event.edited_lines);
            if (edited.length > 0) onFileEditedRef.current?.(edited[edited.length - 1]);
          } else if (event.type === "summary") {
            updateTurn((t) => ({ ...t, summary: event.text }));
          } else if (event.type === "done") {
            setFiles(event.files);
            setBundle(event.bundle ?? null);
            setProblem(event.problem ?? null);
            setEditedLines(event.edited_lines);
            updateTurn((t) => ({ ...t, done: event }));
          } else if (event.type === "error") {
            updateTurn((t) => ({ ...t, error: event.message }));
          }
        }
      } catch (err) {
        if (controller.signal.aborted) {
          // Stopped after files changed: the last checked bundle is for other files.
          if (filesChanged) {
            setBundle(null);
            setProblem("Stopped before this version was built and run.");
          }
        } else {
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

  return { turns, files, bundle, problem, editedLines, running, liveReply, run, stop, reset };
}
