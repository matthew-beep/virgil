"use client";

import type { ButtonHTMLAttributes } from "react";

export type ChipProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  pressed?: boolean;
};

// Toggleable filter chip.
export default function Chip({ pressed, type = "button", className, ...props }: ChipProps) {
  const extra = className ? ` ${className}` : "";
  return <button type={type} aria-pressed={pressed} className={`chip${extra}`} {...props} />;
}
