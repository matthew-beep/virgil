"use client";

import { Tabs as BaseTabs } from "@base-ui/react/tabs";

// Tabs: Base UI's Tabs, styled with our tokens. Base UI handles keyboard
// navigation (arrow keys, Home/End), roving tabindex, and aria-controls /
// aria-labelledby wiring; these wrappers only add classes.
export function Tabs({ className, ...props }: BaseTabs.Root.Props) {
  return <BaseTabs.Root className={classes("tabs", className)} {...props} />;
}

export function TabList({ className, ...props }: BaseTabs.List.Props) {
  return <BaseTabs.List className={classes("tab-list", className)} {...props} />;
}

export function Tab({ className, ...props }: BaseTabs.Tab.Props) {
  return <BaseTabs.Tab className={classes("tab", className)} {...props} />;
}

export function TabIndicator({ className, ...props }: BaseTabs.Indicator.Props) {
  return <BaseTabs.Indicator className={classes("tab-indicator", className)} {...props} />;
}

export function TabPanel({ className, ...props }: BaseTabs.Panel.Props) {
  return <BaseTabs.Panel className={classes("tab-panel", className)} {...props} />;
}

// Base UI's className can also be a function of state; ours are plain strings.
function classes(base: string, extra: unknown) {
  return typeof extra === "string" ? `${base} ${extra}` : base;
}
