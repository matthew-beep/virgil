"use client";

import { useState, type FormEvent } from "react";

import Button from "@/components/ui/Button";
import { ApiError } from "@/lib/api";

import "./ProjectNameForm.css";

// Names a new project, or renames one. A refused name (taken, reserved) keeps
// what was typed and says why. `onSave` closes the form when it succeeds.
export default function ProjectNameForm({
  initial = "",
  label,
  onSave,
  onCancel,
}: {
  initial?: string;
  label: string;
  onSave: (name: string) => Promise<unknown>;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      await onSave(name.trim());
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn’t save the project.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form
      className="project-form"
      onSubmit={submit}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        // Closes the form only, not a panel it sits in.
        e.stopPropagation();
        onCancel();
      }}
    >
      <input
        autoFocus
        aria-label={label}
        placeholder="Project name"
        maxLength={60}
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <Button type="submit" disabled={!name.trim() || saving}>
        Save
      </Button>
      <Button variant="ghost" onClick={onCancel}>
        Cancel
      </Button>
      {error && (
        <p className="project-form-error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
