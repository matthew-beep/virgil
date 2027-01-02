"use client";

import DateField from "@/components/ui/DateField";
import NumberField from "@/components/ui/NumberField";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/Select";
import Switch from "@/components/ui/Switch";
import TextField from "@/components/ui/TextField";

import type { Field, Value } from "./types";

// The kind picks the control, so nobody chooses one (Page Format §4).
export default function FieldInput({
  field,
  value,
  onChange,
}: {
  field: Field;
  value: Value | undefined;
  onChange: (value: Value) => void;
}) {
  switch (field.kind) {
    case "number":
      return (
        <NumberField
          label={field.name}
          unit={field.unit}
          step={field.unit === "lb" ? 5 : 1}
          value={typeof value === "number" ? value : null}
          onChange={onChange}
        />
      );
    case "date":
      return <DateField label={field.name} value={typeof value === "string" ? value : ""} onChange={onChange} />;
    case "yes_no":
      return (
        <div className="field">
          <span className="field-label">{field.name}</span>
          <Switch checked={value === true} onCheckedChange={onChange} aria-label={field.name} />
        </div>
      );
    case "choice": {
      const options = field.options ?? [];
      if (options.length <= 3) {
        return (
          <div className="field">
            <span className="field-label">{field.name}</span>
            <SegmentedControl
              aria-label={field.name}
              options={options.map((o) => ({ value: o, label: o }))}
              value={typeof value === "string" ? value : ""}
              onChange={onChange}
            />
          </div>
        );
      }
      return (
        <div className="field">
          <span className="field-label">{field.name}</span>
          <Select value={typeof value === "string" ? value : null} onValueChange={(v) => onChange(v == null ? null : String(v))}>
            <SelectTrigger className="field-select" aria-label={field.name}>
              <SelectValue>{(v) => (v ? String(v) : "Choose")}</SelectValue>
            </SelectTrigger>
            <SelectContent>
              {options.map((o) => (
                <SelectItem key={o} value={o}>
                  {o}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      );
    }
    default:
      return <TextField label={field.name} value={typeof value === "string" ? value : ""} onChange={onChange} />;
  }
}
