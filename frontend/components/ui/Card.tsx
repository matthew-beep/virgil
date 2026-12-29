"use client";

import type { HTMLMotionProps } from "motion/react";

import Rise from "./Rise";

export type CardWash = "virgil" | "slow" | "attention";

export type CardProps = HTMLMotionProps<"div"> & {
  wash?: CardWash;
};

// A glass surface that rises in and fades on Step Away without clipping backdrop-filter.
export default function Card({ className, wash, ...props }: CardProps) {
  const extra = className ? ` ${className}` : "";
  return <Rise className={`card${extra}`} data-wash={wash} {...props} />;
}
