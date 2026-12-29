"use client";

import { Switch as BaseSwitch } from "@base-ui/react/switch";

export type SwitchProps = {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  "aria-label": string;
  className?: string;
  disabled?: boolean;
};

// Accessible toggle switch built on Base UI's Switch.
export default function Switch({
  checked,
  onCheckedChange,
  "aria-label": ariaLabel,
  className,
  disabled,
}: SwitchProps) {
  const extra = className ? ` ${className}` : "";
  return (
    <BaseSwitch.Root
      render={<button type="button" />}
      nativeButton
      checked={checked}
      onCheckedChange={(next) => onCheckedChange(next)}
      aria-label={ariaLabel}
      disabled={disabled}
      className={`switch${extra}`}
    >
      <BaseSwitch.Thumb />
    </BaseSwitch.Root>
  );
}
