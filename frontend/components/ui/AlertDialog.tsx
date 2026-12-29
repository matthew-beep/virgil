"use client";

import { AlertDialog as BaseAlertDialog } from "@base-ui/react/alert-dialog";
import type { ReactNode } from "react";

// Confirmation dialogs for destructive or irreversible actions: Base UI's
// AlertDialog, styled with Paper & Key tokens (globals.css). Unlike Dialog,
// clicking the backdrop doesn't dismiss it unintentionally.
export const AlertDialog = BaseAlertDialog.Root;

export function AlertDialogTrigger({ className, ...props }: BaseAlertDialog.Trigger.Props) {
  return <BaseAlertDialog.Trigger className={typeof className === "string" ? className : undefined} {...props} />;
}

export function AlertDialogContent({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <BaseAlertDialog.Portal>
      <BaseAlertDialog.Backdrop className="alert-dialog-backdrop" />
      <BaseAlertDialog.Popup className={className ? `alert-dialog ${className}` : "alert-dialog"}>
        {children}
      </BaseAlertDialog.Popup>
    </BaseAlertDialog.Portal>
  );
}

export function AlertDialogTitle({ className, ...props }: BaseAlertDialog.Title.Props) {
  return <BaseAlertDialog.Title className={classes("alert-dialog-title", className)} {...props} />;
}

export function AlertDialogDescription({ className, ...props }: BaseAlertDialog.Description.Props) {
  return <BaseAlertDialog.Description className={classes("alert-dialog-description", className)} {...props} />;
}

export function AlertDialogActions({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={className ? `alert-dialog-actions ${className}` : "alert-dialog-actions"}>{children}</div>;
}

export function AlertDialogClose({ className, ...props }: BaseAlertDialog.Close.Props) {
  return <BaseAlertDialog.Close className={typeof className === "string" ? className : undefined} {...props} />;
}

function classes(base: string, extra: unknown) {
  return typeof extra === "string" ? `${base} ${extra}` : base;
}
