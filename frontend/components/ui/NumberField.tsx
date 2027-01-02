"use client";

import { Minus, Plus } from "lucide-react";
import { useId } from "react";

export type NumberFieldProps = {
  label: string;
  value: number | null;
  onChange: (value: number | null) => void;
  unit?: string;
  // How far − and + move it.
  step?: number;
  className?: string;
};

// A labelled number box with − and + either side, big enough to hit at the gym.
export default function NumberField({ label, value, onChange, unit, step = 1, className }: NumberFieldProps) {
  const id = useId();
  const nudge = (by: number) => onChange(Math.max(0, Math.round(((value ?? 0) + by) * 100) / 100));
  return (
    <div className={`field${className ? ` ${className}` : ""}`}>
      <label className="field-label" htmlFor={id}>
        {label}
        {unit && <span className="field-unit">, {unit}</span>}
      </label>
      <div className="field-number">
        <button type="button" className="field-step" aria-label={`${label} down by ${step}`} onClick={() => nudge(-step)}>
          <Minus size={15} strokeWidth={2} aria-hidden="true" />
        </button>
        <input
          id={id}
          className="field-input"
          type="text"
          inputMode="decimal"
          value={value ?? ""}
          onChange={(e) => {
            const text = e.target.value.trim();
            if (text === "") return onChange(null);
            const n = Number(text);
            if (!Number.isNaN(n)) onChange(n);
          }}
        />
        <button type="button" className="field-step" aria-label={`${label} up by ${step}`} onClick={() => nudge(step)}>
          <Plus size={15} strokeWidth={2} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
