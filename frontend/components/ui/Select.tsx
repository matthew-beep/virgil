"use client";

import { Select as BaseSelect } from "@base-ui/react/select";
import { Check, ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

// Custom select dropdowns: Base UI's Select styled with Paper & Key glass
// tokens (globals.css). Replaces native <select> with accessible keyboard
// navigation, typeahead, and portal positioning.
export const Select = BaseSelect.Root;

export function SelectTrigger({
  className,
  children,
  ...props
}: BaseSelect.Trigger.Props & { children?: ReactNode }) {
  return (
    <BaseSelect.Trigger className={classes("select-trigger", className)} {...props}>
      {children}
      <BaseSelect.Icon className="select-icon">
        <ChevronDown size={13} strokeWidth={2} aria-hidden="true" />
      </BaseSelect.Icon>
    </BaseSelect.Trigger>
  );
}

export function SelectValue({ className, ...props }: BaseSelect.Value.Props) {
  return <BaseSelect.Value className={classes("select-value", className)} {...props} />;
}

export function SelectContent({
  side = "bottom",
  align = "start",
  sideOffset = 4,
  className,
  children,
}: {
  side?: BaseSelect.Positioner.Props["side"];
  align?: BaseSelect.Positioner.Props["align"];
  sideOffset?: number;
  className?: string;
  children: ReactNode;
}) {
  return (
    <BaseSelect.Portal>
      <BaseSelect.Positioner
        className="select-positioner"
        side={side}
        align={align}
        sideOffset={sideOffset}
        alignItemWithTrigger={false}
      >
        <BaseSelect.Popup className={className ? `select-popup ${className}` : "select-popup"}>
          <BaseSelect.List className="select-list">{children}</BaseSelect.List>
        </BaseSelect.Popup>
      </BaseSelect.Positioner>
    </BaseSelect.Portal>
  );
}

export function SelectItem({
  className,
  children,
  ...props
}: BaseSelect.Item.Props & { children?: ReactNode }) {
  return (
    <BaseSelect.Item className={classes("select-item", className)} {...props}>
      <BaseSelect.ItemText>{children}</BaseSelect.ItemText>
      <BaseSelect.ItemIndicator className="select-item-check">
        <Check size={13} strokeWidth={2.2} aria-hidden="true" />
      </BaseSelect.ItemIndicator>
    </BaseSelect.Item>
  );
}

function classes(base: string, extra: unknown) {
  return typeof extra === "string" ? `${base} ${extra}` : base;
}
