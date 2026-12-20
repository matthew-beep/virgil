"use client";

import type { CSSProperties } from "react";

export type SegmentedOption<T extends string> = {
  value: T;
  label: string;
};

export type SegmentedControlProps<T extends string> = {
  options: readonly SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  "aria-label": string;
  size?: "default" | "sm";
  className?: string;
};

// Sliding raised-key segmented control (used in Settings, JobView, Tasks, Playground).
export default function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  "aria-label": ariaLabel,
  size = "default",
  className,
}: SegmentedControlProps<T>) {
  const index = Math.max(
    0,
    options.findIndex((o) => o.value === value),
  );
  const sizeClass = size === "sm" ? " sm" : "";
  const extra = className ? ` ${className}` : "";
  const style = { "--seg-count": options.length } as CSSProperties;
  return (
    <div className={`seg${sizeClass}${extra}`} role="group" aria-label={ariaLabel} style={style}>
      <span className="seg-pill" aria-hidden="true" style={{ transform: `translateX(${index * 100}%)` }} />
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          className="seg-option"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
