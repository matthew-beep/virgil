"use client";

import { Menu as BaseMenu } from "@base-ui/react/menu";

// Action menus: Base UI's Menu, styled with our tokens (globals.css, "Menus and
// popovers"). Base UI handles opening, positioning, focus and the keyboard;
// these wrappers only add classes. Compose them:
//
//   <Menu>
//     <MenuTrigger aria-label="Options">⋮</MenuTrigger>
//     <MenuContent>
//       <MenuItem onClick={rename}>Rename</MenuItem>
//       <MenuItem tone="danger" onClick={remove}>Delete</MenuItem>
//     </MenuContent>
//   </Menu>
//
// Choosing an item closes the menu and returns focus to the trigger.
export const Menu = BaseMenu.Root;

export function MenuTrigger({ className, ...props }: BaseMenu.Trigger.Props) {
  return <BaseMenu.Trigger className={classes("menu-trigger", className)} {...props} />;
}

export function MenuContent({
  align = "end",
  side = "bottom",
  sideOffset = 4,
  anchor,
  children,
}: {
  align?: BaseMenu.Positioner.Props["align"];
  side?: BaseMenu.Positioner.Props["side"];
  sideOffset?: number;
  anchor?: BaseMenu.Positioner.Props["anchor"];
  children: React.ReactNode;
}) {
  // Portal: rendered into <body>, so the sidebar's overflow and backdrop-filter
  // can't clip it.
  return (
    <BaseMenu.Portal>
      <BaseMenu.Positioner
        className="menu-positioner"
        anchor={anchor}
        align={align}
        side={side}
        sideOffset={sideOffset}
      >
        <BaseMenu.Popup className="menu">{children}</BaseMenu.Popup>
      </BaseMenu.Positioner>
    </BaseMenu.Portal>
  );
}

// `tone="danger"` for destructive actions (Design System: the danger set).
export function MenuItem({ tone, className, ...props }: BaseMenu.Item.Props & { tone?: "danger" }) {
  return <BaseMenu.Item data-tone={tone} className={classes("menu-item", className)} {...props} />;
}

export function MenuRadioGroup(props: BaseMenu.RadioGroup.Props) {
  return <BaseMenu.RadioGroup {...props} />;
}

export function MenuRadioItem({ className, children, ...props }: BaseMenu.RadioItem.Props) {
  return (
    <BaseMenu.RadioItem className={classes("menu-item", className)} {...props}>
      {children}
      <BaseMenu.RadioItemIndicator className="menu-item-check" keepMounted>
        ✓
      </BaseMenu.RadioItemIndicator>
    </BaseMenu.RadioItem>
  );
}

export function MenuSeparator() {
  return <BaseMenu.Separator className="menu-separator" />;
}

// Base UI's className can also be a function of state; ours are plain strings.
function classes(base: string, extra: unknown) {
  return typeof extra === "string" ? `${base} ${extra}` : base;
}
