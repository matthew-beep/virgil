"use client";

export type SwitchProps = {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  "aria-label": string;
  className?: string;
  disabled?: boolean;
};

// Accessible toggle switch.
export default function Switch({
  checked,
  onCheckedChange,
  "aria-label": ariaLabel,
  className,
  disabled,
}: SwitchProps) {
  const extra = className ? ` ${className}` : "";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      className={`switch${extra}`}
      onClick={() => onCheckedChange(!checked)}
    >
      <span />
    </button>
  );
}
