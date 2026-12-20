"use client";

import type { ReactNode } from "react";

import Rise from "./Rise";

export type ScreenHeaderProps = {
  title: ReactNode;
  subtitle?: ReactNode;
  eyebrow?: ReactNode;
  actions?: ReactNode;
  className?: string;
};

// Canonical page header (Home baseline): Geist 30px title, optional eyebrow/subtitle,
// and right-aligned actions sitting directly over the art inside `.stage`.
export default function ScreenHeader({ title, subtitle, eyebrow, actions, className }: ScreenHeaderProps) {
  const extra = className ? ` ${className}` : "";
  return (
    <Rise className={`screen-head${extra}`}>
      <div className="screen-head-text">
        {eyebrow}
        <h1 className="screen-title">{title}</h1>
        {subtitle && <span className="screen-sub">{subtitle}</span>}
      </div>
      {actions && <div className="screen-head-side">{actions}</div>}
    </Rise>
  );
}
