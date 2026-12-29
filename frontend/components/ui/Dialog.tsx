"use client";

import { Dialog as BaseDialog } from "@base-ui/react/dialog";

// Modal dialogs, lightboxes, and slide-over panels: Base UI's Dialog, which
// handles portaling into <body>, backdrop dismissal, Esc, focus trapping, and
// returning focus to the trigger.
export const Dialog = BaseDialog.Root;
export const DialogPortal = BaseDialog.Portal;

export function DialogTrigger({ className, ...props }: BaseDialog.Trigger.Props) {
  return <BaseDialog.Trigger className={classes("dialog-trigger", className)} {...props} />;
}

export function DialogBackdrop({ className, ...props }: BaseDialog.Backdrop.Props) {
  return <BaseDialog.Backdrop className={classes("dialog-backdrop", className)} {...props} />;
}

export function DialogPopup({ className, ...props }: BaseDialog.Popup.Props) {
  return <BaseDialog.Popup className={classes("dialog-popup", className)} {...props} />;
}

export function DialogTitle({ className, ...props }: BaseDialog.Title.Props) {
  return <BaseDialog.Title className={classes("dialog-title", className)} {...props} />;
}

export function DialogDescription({ className, ...props }: BaseDialog.Description.Props) {
  return <BaseDialog.Description className={classes("dialog-description", className)} {...props} />;
}

export function DialogClose({ className, ...props }: BaseDialog.Close.Props) {
  return <BaseDialog.Close className={classes("dialog-close", className)} {...props} />;
}

function classes(base: string, extra: unknown) {
  return typeof extra === "string" ? `${base} ${extra}` : base;
}
