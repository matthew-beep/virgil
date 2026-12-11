"use client";

import type { HTMLMotionProps } from "motion/react";

import Rise from "./Rise";

export type CardProps = HTMLMotionProps<"div">;

// A glass surface that rises in and fades on Step Away without clipping backdrop-filter.
export default function Card({ className, ...props }: CardProps) {
  const extra = className ? ` ${className}` : "";
  return <Rise className={`card${extra}`} {...props} />;
}
