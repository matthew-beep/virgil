"use client";

import type { ButtonHTMLAttributes } from "react";

export type ButtonVariant = "default" | "primary" | "ghost" | "danger";

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
};

// Raised key (default), primary cream key (one per view), ghost, or danger.
export default function Button({ variant = "default", type = "button", className, ...props }: ButtonProps) {
  const variantClass = variant === "default" ? "" : ` ${variant}`;
  const extra = className ? ` ${className}` : "";
  return <button type={type} className={`btn${variantClass}${extra}`} {...props} />;
}
