"use client";

import type { ButtonHTMLAttributes } from "react";

export type ButtonVariant = "default" | "primary" | "ghost" | "danger";
export type ButtonSize = "default" | "sm";

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
};

// Raised key (default), primary cream key (one per view), ghost, or danger.
export default function Button({ variant = "default", size = "default", type = "button", className, ...props }: ButtonProps) {
  const variantClass = variant === "default" ? "" : ` ${variant}`;
  const sizeClass = size === "default" ? "" : ` ${size}`;
  const extra = className ? ` ${className}` : "";
  return <button type={type} className={`btn${variantClass}${sizeClass}${extra}`} {...props} />;
}
