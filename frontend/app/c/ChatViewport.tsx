"use client";

import { useEffect, useImperativeHandle, useRef, useState, type ReactNode, type Ref } from "react";

export type ChatViewportHandle = {
  // Jump to the bottom and follow new content.
  pin: () => void;
  // Scroll the last `.turn` to the top of the list and stop following.
  anchorLastTurn: () => void;
};

// Within this many px of the bottom counts as "at the bottom".
const NEAR_BOTTOM = 80;
// Jump to latest shows only when scrolled up further than this.
const SHOW_JUMP = 160;
// A panel the user toggles may animate for this long (the work trace: 420ms).
const TOGGLE_MS = 450;

// The scrolling message list. Follows new content only while the user is
// following: scrolling up (any amount) stops it, scrolling back to the bottom
// or clicking Jump to latest resumes it. Sending anchors the new turn at the
// top instead of following (see docs/planning/"Bugs and Fixes.md").
//
// The last `.turn` is at least one screen tall (CSS), so it can always be
// scrolled to the top.
export default function ChatViewport({ ref, children }: { ref: Ref<ChatViewportHandle>; children: ReactNode }) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);

  const following = useRef(true);
  // scrollTop at the last scroll event, to tell the direction of the next one.
  const lastTop = useRef(0);
  // Where our last programmatic scroll landed; a scroll event there is ours, not the user's.
  const expectedTop = useRef<number | null>(null);
  // scrollHeight when last checked, to notice content growing below.
  const lastHeight = useRef(0);
  // Width when last checked: a narrower column (the stage opening) rewraps the
  // text taller, which isn't new content.
  const lastWidth = useRef(0);
  // Content grew below while not following: label the button "New messages".
  const grewBelow = useRef(false);
  // The user just opened or closed a panel: resizes until this time are theirs.
  const userToggleUntil = useRef(0);

  const [jump, setJump] = useState<null | "latest" | "new">(null);

  // Show or hide the jump button to match the refs.
  function sync() {
    const el = scrollerRef.current;
    if (!el) return;
    const show = !following.current && distanceFromBottom(el) > SHOW_JUMP;
    setJump(show ? (grewBelow.current ? "new" : "latest") : null);
  }

  // Scroll instantly, recording where we landed so the scroll event is ignored.
  function scrollToTop(top: number) {
    const el = scrollerRef.current!;
    el.scrollTop = top;
    expectedTop.current = el.scrollTop;
    lastTop.current = el.scrollTop;
    lastHeight.current = el.scrollHeight;
  }

  useImperativeHandle(ref, () => ({
    pin() {
      if (!scrollerRef.current) return;
      following.current = true;
      grewBelow.current = false;
      scrollToTop(scrollerRef.current.scrollHeight);
      sync();
    },
    anchorLastTurn() {
      const el = scrollerRef.current;
      const turn = contentRef.current?.lastElementChild;
      if (!el || !turn?.classList.contains("turn")) return;
      following.current = false;
      grewBelow.current = false;
      const padTop = parseFloat(getComputedStyle(el).paddingTop);
      scrollToTop(el.scrollTop + turn.getBoundingClientRect().top - el.getBoundingClientRect().top - padTop);
      sync();
    },
  }));

  // Any height change (tokens, markdown re-flow, Thinking panel, window resize):
  // stay at the bottom while following.
  useEffect(() => {
    const el = scrollerRef.current!;
    const observer = new ResizeObserver(() => {
      // Unmounting: React has cleared the ref, but this effect's cleanup hasn't run yet.
      if (!scrollerRef.current) return;
      const reflowed = el.clientWidth !== lastWidth.current;
      lastWidth.current = el.clientWidth;
      const grew = el.scrollHeight > lastHeight.current && !reflowed;
      lastHeight.current = el.scrollHeight;
      if (performance.now() < userToggleUntil.current) {
        // Don't move what the user just opened; keep following only if still at the bottom.
        following.current = distanceFromBottom(el) < NEAR_BOTTOM;
      } else if (following.current) {
        scrollToTop(el.scrollHeight);
      } else if (grew) {
        grewBelow.current = true;
      }
      sync();
    });
    observer.observe(el);
    observer.observe(contentRef.current!);
    return () => observer.disconnect();
  }, []);

  function handleScroll() {
    const el = scrollerRef.current!;
    const top = el.scrollTop;
    const ours = top === expectedTop.current;
    expectedTop.current = null;
    if (!ours) {
      if (top < lastTop.current) {
        following.current = false;
      } else if (distanceFromBottom(el) < NEAR_BOTTOM) {
        following.current = true;
        grewBelow.current = false;
      }
    }
    lastTop.current = top;
    sync();
  }

  function handleClickCapture(e: React.MouseEvent) {
    // <summary> panels open at once; [data-toggle] ones animate, so the window
    // covers every resize of the animation.
    if (!(e.target as Element).closest("summary, [data-toggle]")) return;
    userToggleUntil.current = performance.now() + TOGGLE_MS;
  }

  function jumpToLatest() {
    const el = scrollerRef.current!;
    following.current = true;
    grewBelow.current = false;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: el.scrollHeight, behavior: reduce ? "auto" : "smooth" });
    sync();
  }

  return (
    <div className="viewport">
      <div className="messages" ref={scrollerRef} onScroll={handleScroll}>
        <div className="messages-col" ref={contentRef} onClickCapture={handleClickCapture}>
          {children}
        </div>
      </div>
      {jump && (
        <button type="button" className="jump-latest" onClick={jumpToLatest}>
          {jump === "new" ? "New messages" : "Jump to latest"} ↓
        </button>
      )}
    </div>
  );
}

function distanceFromBottom(el: HTMLElement) {
  return el.scrollHeight - el.scrollTop - el.clientHeight;
}
