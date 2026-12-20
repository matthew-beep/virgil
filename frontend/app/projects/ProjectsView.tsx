"use client";

// The /projects page: every project as a card, with what's in it. Only tasks
// belong to projects so far; chats, pages and files join later
// (docs/specs/Projects.md), and a card will then open the project's own page.

import Link from "next/link";
import { useState } from "react";

import ProjectNameForm from "@/components/projects/ProjectNameForm";
import { projectColor } from "@/components/projects/projectColor";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/Menu";
import ScreenHeader from "@/components/ui/ScreenHeader";
import { useCreateProject, useProjects, useUpdateProject } from "@/hooks/useProjects";
import { ApiError, type ProjectListRow } from "@/lib/api";

import "./Projects.css";

export default function ProjectsView() {
  const projects = useProjects();
  const create = useCreateProject();
  const [adding, setAdding] = useState(false);

  const all = projects.data?.projects ?? [];
  const active = all.filter((p) => !p.archived);
  const archived = all.filter((p) => p.archived);

  return (
    <div className="stage scrolls projects-page">
      <ScreenHeader
        title="Projects"
        subtitle="Areas of work, and what belongs to each."
        actions={
          <Button variant="primary" disabled={adding} onClick={() => setAdding(true)}>
            + New project
          </Button>
        }
      />

      {adding && (
        <Card className="projects-form-card">
          <ProjectNameForm
            label="New project"
            onCancel={() => setAdding(false)}
            onSave={async (name) => {
              await create.mutateAsync(name);
              setAdding(false);
            }}
          />
        </Card>
      )}

      {projects.isPending && <p className="projects-note">Loading projects…</p>}
      {projects.isError && (
        <p className="projects-note projects-error">Couldn’t load projects: {errorText(projects.error)}</p>
      )}
      {projects.isSuccess && active.length === 0 && !adding && (
        <p className="projects-note">No projects yet. Make one to group related tasks.</p>
      )}

      {active.length > 0 && (
        <ul className="projects-grid">
          {active.map((p) => (
            <ProjectCard key={p.id} project={p} />
          ))}
        </ul>
      )}

      {archived.length > 0 && (
        <details className="projects-archived">
          <summary>Archived ({archived.length})</summary>
          <ul className="projects-grid">
            {archived.map((p) => (
              <ProjectCard key={p.id} project={p} />
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function ProjectCard({ project: p }: { project: ProjectListRow }) {
  const update = useUpdateProject();
  const [renaming, setRenaming] = useState(false);

  if (renaming) {
    return (
      <li className="projects-card-item">
        <Card className="projects-card editing">
          <ProjectNameForm
            initial={p.name}
            label={`Rename ${p.name}`}
            onCancel={() => setRenaming(false)}
            onSave={async (name) => {
              await update.mutateAsync({ id: p.id, changes: { name } });
              setRenaming(false);
            }}
          />
        </Card>
      </li>
    );
  }

  return (
    <li className="projects-card-item">
      <Card className="projects-card">
        <Link href={`/tasks?project=${encodeURIComponent(p.name)}`} className="projects-link">
          <span className="projects-name">
            <span className="projects-dot" style={{ background: projectColor(p.name) ?? undefined }} />
            {p.name}
          </span>
          <span className="projects-count">
            {p.open_tasks === 0 ? "No open tasks" : `${p.open_tasks} open ${p.open_tasks === 1 ? "task" : "tasks"}`}
          </span>
        </Link>
        <Menu>
          <MenuTrigger className="projects-more" aria-label={`Options for ${p.name}`}>
            ⋮
          </MenuTrigger>
          <MenuContent>
          {/* Deferred so the menu closes first and the form keeps the focus. */}
          <MenuItem onClick={() => queueMicrotask(() => setRenaming(true))}>Rename</MenuItem>
          <MenuItem onClick={() => update.mutate({ id: p.id, changes: { archived: !p.archived } })}>
            {p.archived ? "Restore" : "Archive"}
          </MenuItem>
        </MenuContent>
        </Menu>
        {update.error && <p className="projects-note projects-error">{errorText(update.error)}</p>}
      </Card>
    </li>
  );
}

function errorText(error: Error): string {
  return error instanceof ApiError ? error.detail : error.message;
}
