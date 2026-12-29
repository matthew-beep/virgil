"use client";

import { Button as BaseButton } from "@base-ui/react/button";
import type { Ref } from "react";

export type ButtonVariant = "default" | "primary" | "ghost" | "danger";
export type ButtonSize = "default" | "sm";

export type ButtonProps = Omit<BaseButton.Props, "className"> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
  ref?: Ref<HTMLButtonElement>;
};

// Raised key (default), primary cream key (one per view), ghost, or danger.
// Wraps Base UI's Button so callers can compose `render={<Link ... />}` or forward refs.
export default function Button({
  variant = "default",
  size = "default",
  type,
  render,
  nativeButton,
  className,
  ...props
}: ButtonProps) {
  const variantClass = variant === "default" ? "" : ` ${variant}`;
  const sizeClass = size === "default" ? "" : ` ${size}`;
  const extra = className ? ` ${className}` : "";
  const isNative = nativeButton ?? !render;
  return (
    <BaseButton
      render={render}
      nativeButton={isNative}
      type={isNative ? (type ?? "button") : type}
      className={`btn${variantClass}${sizeClass}${extra}`}
      {...props}
    />
  );
}
