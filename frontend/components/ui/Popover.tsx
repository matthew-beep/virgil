"use client";

import { Popover as BasePopover } from "@base-ui/react/popover";

// Floating panels with any content (a confirmation, later filters or pickers):
// Base UI's Popover, styled with our tokens (globals.css, "Menus and popovers").
// Base UI handles positioning, outside-click and Esc to close, and moving focus
// in and back out. For a list of actions, use Menu instead.
//
// Opened by its own <PopoverTrigger>, or controlled with `open`/`onOpenChange`
// and positioned against any element with `anchor`:
//
//   <Popover open={open} onOpenChange={setOpen}>
//     <PopoverContent anchor={rowRef}>
//       <PopoverTitle>Delete this?</PopoverTitle>
//       <PopoverClose className="btn">Cancel</PopoverClose>
//     </PopoverContent>
//   </Popover>
export const Popover = BasePopover.Root;

export function PopoverTrigger({ className, ...props }: BasePopover.Trigger.Props) {
  return <BasePopover.Trigger className={typeof className === "string" ? className : undefined} {...props} />;
}

export function PopoverContent({
  anchor,
  align = "center",
  side = "bottom",
  sideOffset = 4,
  className,
  children,
}: {
  // Position against this element instead of the trigger.
  anchor?: BasePopover.Positioner.Props["anchor"];
  align?: BasePopover.Positioner.Props["align"];
  side?: BasePopover.Positioner.Props["side"];
  sideOffset?: number;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <BasePopover.Portal>
      <BasePopover.Positioner
        className="popover-positioner"
        anchor={anchor}
        align={align}
        side={side}
        sideOffset={sideOffset}
      >
        <BasePopover.Popup className={className ? `popover ${className}` : "popover"}>{children}</BasePopover.Popup>
      </BasePopover.Positioner>
    </BasePopover.Portal>
  );
}

export function PopoverTitle({ children }: { children: React.ReactNode }) {
  return <BasePopover.Title className="popover-title">{children}</BasePopover.Title>;
}

export function PopoverDescription({ children }: { children: React.ReactNode }) {
  return <BasePopover.Description className="popover-description">{children}</BasePopover.Description>;
}

// A button that closes the popover.
export function PopoverClose({ className, ...props }: BasePopover.Close.Props) {
  return <BasePopover.Close className={typeof className === "string" ? className : undefined} {...props} />;
}
