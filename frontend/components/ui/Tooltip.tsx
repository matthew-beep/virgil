"use client";

import { Tooltip as BaseTooltip } from "@base-ui/react/tooltip";
import type { ReactNode } from "react";

// Hover/focus tooltips: Base UI's Tooltip, styled with Paper & Key tokens.
// Handles portal positioning, viewport collision, hover/focus delays, Esc, and ARIA.
export const TooltipProvider = BaseTooltip.Provider;
export const Tooltip = BaseTooltip.Root;

export function TooltipTrigger({ className, ...props }: BaseTooltip.Trigger.Props) {
  return <BaseTooltip.Trigger className={typeof className === "string" ? className : undefined} {...props} />;
}

export function TooltipContent({
  side = "top",
  align = "center",
  sideOffset = 6,
  className,
  children,
}: {
  side?: BaseTooltip.Positioner.Props["side"];
  align?: BaseTooltip.Positioner.Props["align"];
  sideOffset?: number;
  className?: string;
  children: ReactNode;
}) {
  return (
    <BaseTooltip.Portal>
      <BaseTooltip.Positioner className="tooltip-positioner" side={side} align={align} sideOffset={sideOffset}>
        <BaseTooltip.Popup className={className ? `tooltip ${className}` : "tooltip"}>{children}</BaseTooltip.Popup>
      </BaseTooltip.Positioner>
    </BaseTooltip.Portal>
  );
}
