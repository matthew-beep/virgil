import type { CSSProperties, HTMLAttributes } from "react";

export type SkeletonProps = HTMLAttributes<HTMLSpanElement> & {
  width?: CSSProperties["width"];
  height?: CSSProperties["height"];
  // "line" is a rounded text bar; "block" is a square-cornered shape (icon, key, card).
  shape?: "line" | "block";
};

// A placeholder shape that shimmers while its content loads. Decorative: put a
// visually hidden "Loading…" next to a group of these for screen readers.
export default function Skeleton({ width, height, shape = "line", className, style, ...props }: SkeletonProps) {
  const extra = className ? ` ${className}` : "";
  return <span aria-hidden="true" className={`skeleton ${shape}${extra}`} style={{ width, height, ...style }} {...props} />;
}
