"use client";

import type { HTMLAttributes } from "react";

export type PillTone = "neutral" | "done" | "attention" | "slow" | "virgil";

export type PillProps = HTMLAttributes<HTMLSpanElement> & {
  tone?: PillTone;
  dot?: boolean;
};

// Compact status or category pill, optionally prefixed with a matching status dot.
export default function Pill({ tone = "neutral", dot = false, className, children, ...props }: PillProps) {
  const toneClass = tone === "neutral" ? "" : ` ${tone}`;
  const extra = className ? ` ${className}` : "";
  return (
    <span className={`pill${toneClass}${extra}`} {...props}>
      {dot && <span className={`dot${toneClass}`} aria-hidden="true" />}
      {children}
    </span>
  );
}
