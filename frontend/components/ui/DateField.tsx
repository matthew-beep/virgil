"use client";

import { useId } from "react";

export type DateFieldProps = {
  label: string;
  // YYYY-MM-DD, or "" for none.
  value: string;
  onChange: (value: string) => void;
  className?: string;
};

// A labelled date: the browser's own picker, so phones get their native one.
export default function DateField({ label, value, onChange, className }: DateFieldProps) {
  const id = useId();
  return (
    <div className={`field${className ? ` ${className}` : ""}`}>
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      <input id={id} className="field-input" type="date" value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}
