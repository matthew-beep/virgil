"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

import Button, { type ButtonSize, type ButtonVariant } from "@/components/ui/Button";
import { copyText } from "@/lib/format/clipboard";

export type CopyButtonProps = {
  text: string;
  label?: string;
  copiedLabel?: string;
  /** Render only the copy/check icon (sets aria-label and title). */
  iconOnly?: boolean;
  /** Show an icon alongside text (defaults to true when iconOnly is true). */
  showIcon?: boolean;
  iconSize?: number;
  /** Use a plain <button> instead of <Button> when styled by a custom class. */
  unstyled?: boolean;
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
  disabled?: boolean;
  timeoutMs?: number;
};

// Copies `text` to the clipboard and briefly flips to a "Copied" state.
export default function CopyButton({
  text,
  label = "Copy",
  copiedLabel = "Copied",
  iconOnly = false,
  showIcon,
  iconSize = 14,
  unstyled = false,
  variant = "default",
  size = "default",
  className,
  disabled,
  timeoutMs = 1500,
}: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), timeoutMs);
    return () => clearTimeout(timer);
  }, [copied, timeoutMs]);

  const onCopy = () => {
    copyText(text).then((ok) => ok && setCopied(true));
  };

  const withIcon = showIcon ?? iconOnly;
  const activeLabel = copied ? copiedLabel : label;
  const content = (
    <>
      {withIcon &&
        (copied ? (
          <Check size={iconSize} strokeWidth={2} aria-hidden="true" />
        ) : (
          <Copy size={iconSize} strokeWidth={2} aria-hidden="true" />
        ))}
      {!iconOnly && activeLabel}
    </>
  );

  if (unstyled) {
    return (
      <button
        type="button"
        className={className}
        disabled={disabled}
        aria-label={iconOnly ? activeLabel : undefined}
        title={iconOnly ? activeLabel : undefined}
        onClick={onCopy}
      >
        {content}
      </button>
    );
  }

  return (
    <Button
      variant={variant}
      size={size}
      className={className}
      disabled={disabled}
      aria-label={iconOnly ? activeLabel : undefined}
      title={iconOnly ? activeLabel : undefined}
      onClick={onCopy}
    >
      {content}
    </Button>
  );
}
