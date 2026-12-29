"use client";

import { Collapsible as BaseCollapsible } from "@base-ui/react/collapsible";

// Collapsible disclosures: Base UI's Collapsible handles aria-expanded,
// aria-controls, keyboard activation, and open/closed state attributes.
export function Collapsible({ className, ...props }: BaseCollapsible.Root.Props) {
  return <BaseCollapsible.Root className={classes("collapsible", className)} {...props} />;
}

export function CollapsibleTrigger({ className, ...props }: BaseCollapsible.Trigger.Props) {
  return <BaseCollapsible.Trigger className={classes("collapsible-trigger", className)} {...props} />;
}

export function CollapsiblePanel({ className, ...props }: BaseCollapsible.Panel.Props) {
  return <BaseCollapsible.Panel className={classes("collapsible-panel", className)} {...props} />;
}

function classes(base: string, extra: unknown) {
  return typeof extra === "string" ? `${base} ${extra}` : base;
}
