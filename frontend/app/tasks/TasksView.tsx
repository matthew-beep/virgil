"use client";

// The /tasks page: Notion-inspired calm workspace in Paper & Key.
// View tabs (List | Board), collapsible groups, folded sub-items, inline
// "+ New task" per group, and a Side Peek drawer that opens any task as a
// clean mini-doc (backed by GET/POST/PATCH /api/tasks).

import {
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { useRouter, useSearchParams } from "next/navigation";

import ProjectNameForm from "@/components/projects/ProjectNameForm";
import { projectColor } from "@/components/projects/projectColor";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@/components/ui/Menu";
import ScreenHeader from "@/components/ui/ScreenHeader";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { useCreateProject, useProjects } from "@/hooks/useProjects";
import { useCreateTask, useTask, useTasks, useUpdateTask } from "@/hooks/useTasks";
import { ApiError, type TaskRow, type TaskStatus, type TaskUpdate } from "@/lib/api";

import "./Tasks.css";

type Layout = "list" | "board";
type GroupBy = "status" | "project";

const ALL = "";
const GENERAL = "none";

const LAYOUT_OPTIONS = [
  { value: "list" as const, label: "List" },
  { value: "board" as const, label: "Board" },
];

const STATUS_META: Record<TaskStatus, { label: string; next: TaskStatus }> = {
  todo: { label: "Up next", next: "in_progress" },
  in_progress: { label: "In progress", next: "done" },
  done: { label: "Completed", next: "todo" },
  dropped: { label: "Dropped", next: "todo" },
};

export default function TasksView() {
  const [layout, setLayout] = useState<Layout>("list");
  const [groupBy, setGroupBy] = useState<GroupBy>("status");
  // The filter lives in the URL, so a project can link to its tasks.
  const router = useRouter();
  const project = useSearchParams().get("project") ?? ALL;
  const setProject = (next: string) =>
    router.replace(next === ALL ? "/tasks" : `/tasks?project=${encodeURIComponent(next)}`);
  const [showDropped, setShowDropped] = useState(false);
  const [search, setSearch] = useState("");
  const text = useDeferredValue(search);

  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(() => new Set(["status:done"]));
  const [openSubs, setOpenSubs] = useState<Set<string>>(() => new Set());
  const [addingInGroup, setAddingInGroup] = useState<string | null>(null);
  const [inlineTitle, setInlineTitle] = useState("");
  const [peekRef, setPeekRef] = useState<string | null>(null);

  const statuses: TaskStatus[] = showDropped
    ? ["todo", "in_progress", "done", "dropped"]
    : ["todo", "in_progress", "done"];

  const tasks = useTasks({ project: project || undefined, statuses, text });
  const update = useUpdateTask();
  const create = useCreateTask();

  const rows = tasks.data?.tasks ?? [];
  const projectList = useProjects().data;
  const projects = useMemo(
    () => (projectList?.projects ?? []).filter((p) => !p.archived).map((p) => p.name),
    [projectList],
  );

  // Partition rows into top-level tasks and children keyed by parent ref.
  const { topLevel, childrenByParent } = useMemo(() => {
    const shown = new Set(rows.map((r) => r.ref));
    const map = new Map<string, TaskRow[]>();
    const top: TaskRow[] = [];
    for (const r of rows) {
      if (r.parent && shown.has(r.parent)) {
        const list = map.get(r.parent) ?? [];
        list.push(r);
        map.set(r.parent, list);
      } else {
        top.push(r);
      }
    }
    return { topLevel: top, childrenByParent: map };
  }, [rows]);

  const inProgressCount = topLevel.filter((t) => t.status === "in_progress").length;
  const todoCount = topLevel.filter((t) => t.status === "todo").length;

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        if (addingInGroup) setAddingInGroup(null);
        else if (peekRef) setPeekRef(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [addingInGroup, peekRef]);

  const change = (ref: string, changes: TaskUpdate) => update.mutate({ ref, changes });

  const toggleGroup = (key: string) =>
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const toggleSubs = (ref: string) =>
    setOpenSubs((prev) => {
      const next = new Set(prev);
      if (next.has(ref)) next.delete(ref);
      else next.add(ref);
      return next;
    });

  const handleInlineAdd = (e: FormEvent, groupKey: string) => {
    e.preventDefault();
    const title = inlineTitle.trim();
    if (!title) return;

    // Only the first colon: a project's name can have its own.
    const cut = groupKey.indexOf(":");
    const kind = groupKey.slice(0, cut);
    const val = groupKey.slice(cut + 1);
    const targetProject =
      kind === "project"
        ? val === GENERAL
          ? null
          : val
        : project && project !== GENERAL
          ? project
          : null;
    const targetStatus: TaskStatus | undefined =
      kind === "status" && val !== "todo" ? (val as TaskStatus) : undefined;

    create.mutate(
      { title, notes: "", project: targetProject },
      {
        onSuccess: (created) => {
          setInlineTitle("");
          setAddingInGroup(null);
          if (targetStatus) {
            update.mutate({ ref: created.ref, changes: { status: targetStatus } });
          }
        },
      },
    );
  };

  const handleNewTopTask = () => {
    const targetProject = project && project !== GENERAL ? project : null;
    create.mutate(
      { title: "Untitled task", notes: "", project: targetProject },
      {
        onSuccess: (created) => {
          setPeekRef(created.ref);
        },
      },
    );
  };

  const error = update.error ?? create.error;
  const projectLabel = project === ALL ? "All" : project === GENERAL ? "General" : project;

  // Build groups for List view.
  const listGroups = useMemo(() => {
    if (groupBy === "status") {
      const defs: { key: string; status: TaskStatus; placeholder: string }[] = [
        { key: "status:in_progress", status: "in_progress", placeholder: "New in-progress task…" },
        { key: "status:todo", status: "todo", placeholder: "New task…" },
        { key: "status:done", status: "done", placeholder: "Add completed task…" },
      ];
      if (showDropped) defs.push({ key: "status:dropped", status: "dropped", placeholder: "Add dropped task…" });
      return defs.map((d) => ({
        key: d.key,
        kind: "status" as const,
        status: d.status,
        label: STATUS_META[d.status].label,
        color: null as string | null,
        placeholder: d.placeholder,
        items: topLevel.filter((t) => t.status === d.status),
      }));
    }

    // Archived projects aren't offered, but their tasks still need a group.
    const archived = new Set<string>();
    for (const t of topLevel) if (t.project && !projects.includes(t.project)) archived.add(t.project);

    const projOrder: (string | null)[] =
      project === ALL
        ? [...projects, ...archived, null]
        : project === GENERAL
          ? [null]
          : [project];

    return projOrder.map((p) => ({
      key: `project:${p ?? GENERAL}`,
      kind: "project" as const,
      status: null as TaskStatus | null,
      label: p ?? "General",
      color: projectColor(p),
      placeholder: p ? `New task in ${p}…` : "New General task…",
      items: topLevel.filter((t) => t.project === p),
    }));
  }, [groupBy, project, projects, showDropped, topLevel]);

  const boardCols: { key: string; status: TaskStatus }[] = [
    { key: "status:todo", status: "todo" },
    { key: "status:in_progress", status: "in_progress" },
    { key: "status:done", status: "done" },
  ];

  return (
    <div className="stage scrolls tasks-page">
      <ScreenHeader
        title="Tasks"
        subtitle={tasks.isSuccess ? `${inProgressCount} in progress · ${todoCount} up next` : "Loading…"}
        actions={
          <Button type="button" variant="primary" disabled={create.isPending} onClick={handleNewTopTask}>
            + New
          </Button>
        }
      />

      <Card className="tasks-surface">
        {/* View toggle & compact toolbar */}
        <div className="tasks-toolbar">
            <SegmentedControl
              size="sm"
              aria-label="View"
              options={LAYOUT_OPTIONS}
              value={layout}
              onChange={(next) => {
                setLayout(next);
                setAddingInGroup(null);
              }}
            />

            <div className="tasks-tools">
              {layout === "list" && (
                <button
                  type="button"
                  className="tasks-tool-chip"
                  onClick={() => {
                    setGroupBy((g) => (g === "status" ? "project" : "status"));
                    setAddingInGroup(null);
                  }}
                >
                  Group: {groupBy === "status" ? "Status" : "Project"}
                </button>
              )}

              <Menu>
                <MenuTrigger className={`tasks-tool-chip${project !== ALL ? " active" : ""}`}>
                  {project !== ALL && project !== GENERAL && (
                    <span className="tasks-p-dot" style={{ background: projectColor(project) ?? undefined }} />
                  )}
                  Project: {projectLabel}
                </MenuTrigger>
                <MenuContent>
                  <MenuItem onClick={() => setProject(ALL)}>All</MenuItem>
                  <MenuItem onClick={() => setProject(GENERAL)}>General</MenuItem>
                  {projects.map((p) => (
                    <MenuItem key={p} onClick={() => setProject(p)}>
                      <span className="tasks-p-dot" style={{ background: projectColor(p) ?? undefined }} />
                      {p}
                    </MenuItem>
                  ))}
                  <MenuSeparator />
                  <MenuItem onClick={() => router.push("/projects")}>Manage projects…</MenuItem>
                </MenuContent>
              </Menu>

              {layout === "list" && (
                <button
                  type="button"
                  className={`tasks-tool-chip${showDropped ? " active" : ""}`}
                  onClick={() => setShowDropped((s) => !s)}
                >
                  Dropped
                </button>
              )}

              <label className="tasks-search-wrap">
                <SearchIcon />
                <input
                  type="search"
                  placeholder="Search…"
                  aria-label="Search tasks"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
            </div>
          </div>

          {error && <p className="tasks-note tasks-error">{errorText(error)}</p>}
          {tasks.isError && <p className="tasks-note tasks-error">Couldn’t load tasks: {errorText(tasks.error)}</p>}
          {tasks.isPending && !rows.length && <p className="tasks-note">Loading tasks…</p>}

          {/* LIST VIEW */}
          {layout === "list" && (
            <div className="tasks-groups">
              {listGroups.map((g) => {
                const collapsed = collapsedGroups.has(g.key);
                return (
                  <div key={g.key} className={`tasks-group${collapsed ? " collapsed" : ""}`}>
                    <button
                      type="button"
                      className="tasks-group-head"
                      aria-expanded={!collapsed}
                      onClick={() => toggleGroup(g.key)}
                    >
                      <span className="tasks-group-chev">
                        <ChevronDownIcon />
                      </span>
                      {g.kind === "status" && g.status ? (
                        <span className={`tasks-st-pill ${g.status}`}>{g.label}</span>
                      ) : (
                        <span className="tasks-p-pill">
                          {g.color && <span className="tasks-p-dot" style={{ background: g.color }} />}
                          {g.label}
                        </span>
                      )}
                      <span className="tasks-group-count">{g.items.length}</span>
                    </button>

                    {!collapsed && (
                      <div className="tasks-group-rows">
                        {g.items.map((row) => {
                          const subs = childrenByParent.get(row.ref) ?? [];
                          const subsOpen = subs.length > 0 && openSubs.has(row.ref);
                          const subDone = subs.filter((s) => s.status === "done").length;
                          const color = projectColor(row.project);
                          const closed = row.status === "done" || row.status === "dropped";

                          return (
                            <div key={row.ref} className="tasks-row-block">
                              <div
                                className={`tasks-n-row${closed ? " is-done" : ""}${peekRef === row.ref ? " selected" : ""}`}
                                onClick={() => setPeekRef(row.ref)}
                              >
                                <div className="tasks-n-left">
                                  <button
                                    type="button"
                                    className={`tasks-ring ${row.status}`}
                                    aria-label={closed ? `Reopen ${row.ref}` : `Complete ${row.ref}`}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      change(row.ref, { status: closed ? "todo" : "done" });
                                    }}
                                  >
                                    {row.status === "done" ? <CheckIcon /> : row.status === "dropped" ? "–" : null}
                                  </button>

                                  <span className="tasks-n-title">{row.title}</span>

                                  {subs.length > 0 && (
                                    <button
                                      type="button"
                                      className={`tasks-sub-count${subsOpen ? " open" : ""}`}
                                      aria-expanded={subsOpen}
                                      aria-label="Toggle sub-items"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        toggleSubs(row.ref);
                                      }}
                                    >
                                      <ChevronRightIcon />
                                      {subDone}/{subs.length}
                                    </button>
                                  )}
                                </div>

                                <div className="tasks-n-right">
                                  <span className="tasks-open-hint">Open</span>
                                  {groupBy !== "status" && (
                                    <button
                                      type="button"
                                      className={`tasks-st-pill ${row.status}`}
                                      title="Click to change status"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        change(row.ref, { status: STATUS_META[row.status].next });
                                      }}
                                    >
                                      {STATUS_META[row.status].label}
                                    </button>
                                  )}
                                  {row.spec_path && (
                                    <span className="tasks-p-pill" title={row.spec_path}>
                                      {row.spec_path.split("/").pop()?.replace(/\.md$/, "")}
                                      {row.spec_section ? ` ${row.spec_section}` : ""}
                                    </span>
                                  )}
                                  {groupBy !== "project" && row.project && (
                                    <span className="tasks-p-pill">
                                      {color && <span className="tasks-p-dot" style={{ background: color }} />}
                                      {row.project}
                                    </span>
                                  )}
                                </div>
                              </div>

                              {subsOpen && (
                                <div className="tasks-subitems">
                                  {subs.map((sub) => {
                                    const subClosed = sub.status === "done" || sub.status === "dropped";
                                    return (
                                      <div
                                        key={sub.ref}
                                        className={`tasks-subrow${subClosed ? " is-done" : ""}`}
                                        onClick={() => setPeekRef(sub.ref)}
                                      >
                                        <button
                                          type="button"
                                          className={`tasks-ring small ${sub.status}`}
                                          aria-label={subClosed ? `Reopen ${sub.ref}` : `Complete ${sub.ref}`}
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            change(sub.ref, { status: subClosed ? "todo" : "done" });
                                          }}
                                        >
                                          {sub.status === "done" ? <CheckIcon /> : null}
                                        </button>
                                        <span className="tasks-sub-title">{sub.title}</span>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          );
                        })}

                        {addingInGroup === g.key ? (
                          <form className="tasks-inline-add" onSubmit={(e) => handleInlineAdd(e, g.key)}>
                            <input
                              type="text"
                              autoFocus
                              maxLength={500}
                              placeholder={g.placeholder}
                              value={inlineTitle}
                              onChange={(e) => setInlineTitle(e.target.value)}
                            />
                            <Button type="submit" size="sm" disabled={create.isPending}>
                              Add
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => {
                                setAddingInGroup(null);
                                setInlineTitle("");
                              }}
                            >
                              Cancel
                            </Button>
                          </form>
                        ) : (
                          <button
                            type="button"
                            className="tasks-inline-new"
                            onClick={() => {
                              setAddingInGroup(g.key);
                              setInlineTitle("");
                            }}
                          >
                            + New task
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* BOARD VIEW */}
          {layout === "board" && (
            <div className="tasks-board">
              {boardCols.map((col) => {
                const colItems = topLevel.filter((t) => t.status === col.status);
                return (
                  <div key={col.key} className="tasks-board-col">
                    <div className="tasks-board-head">
                      <span className={`tasks-st-pill ${col.status}`}>{STATUS_META[col.status].label}</span>
                      <span className="tasks-group-count">{colItems.length}</span>
                    </div>

                    {colItems.map((row) => {
                      const subs = childrenByParent.get(row.ref) ?? [];
                      const subDone = subs.filter((s) => s.status === "done").length;
                      const color = projectColor(row.project);
                      return (
                        <div
                          key={row.ref}
                          className={`tasks-board-card${row.status === "done" ? " is-done" : ""}${peekRef === row.ref ? " selected" : ""}`}
                          onClick={() => setPeekRef(row.ref)}
                        >
                          <div className="tasks-board-title">{row.title}</div>
                          <div className="tasks-board-foot">
                            {row.project ? (
                              <span className="tasks-p-pill">
                                {color && <span className="tasks-p-dot" style={{ background: color }} />}
                                {row.project}
                              </span>
                            ) : (
                              <span />
                            )}
                            {subs.length > 0 && (
                              <span className="tasks-sub-count">
                                {subDone}/{subs.length}
                              </span>
                            )}
                          </div>
                        </div>
                      );
                    })}

                    {addingInGroup === col.key ? (
                      <form className="tasks-board-form" onSubmit={(e) => handleInlineAdd(e, col.key)}>
                        <input
                          type="text"
                          autoFocus
                          maxLength={500}
                          placeholder="Task title…"
                          value={inlineTitle}
                          onChange={(e) => setInlineTitle(e.target.value)}
                        />
                        <div className="tasks-board-form-actions">
                          <Button type="submit" size="sm" disabled={create.isPending}>
                            Add
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => {
                              setAddingInGroup(null);
                              setInlineTitle("");
                            }}
                          >
                            Cancel
                          </Button>
                        </div>
                      </form>
                    ) : (
                      <button
                        type="button"
                        className="tasks-board-add"
                        onClick={() => {
                          setAddingInGroup(col.key);
                          setInlineTitle("");
                        }}
                      >
                        + New task
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {tasks.data?.more && (
            <p className="tasks-note">Showing the first {rows.length} tasks. Filter or search to see more.</p>
          )}
      </Card>

      {/* SIDE PEEK DRAWER */}
      <TaskSidePeek
        taskRef={peekRef}
        projects={projects}
        onClose={() => setPeekRef(null)}
        onOpenRef={(ref) => setPeekRef(ref)}
      />
    </div>
  );
}

function TaskSidePeek({
  taskRef,
  projects,
  onClose,
  onOpenRef,
}: {
  taskRef: string | null;
  projects: string[];
  onClose: () => void;
  onOpenRef: (ref: string) => void;
}) {
  const detail = useTask(taskRef);
  const update = useUpdateTask();
  const create = useCreateTask();

  const task = detail.data;
  const [titleDraft, setTitleDraft] = useState("");
  const [notesDraft, setNotesDraft] = useState("");
  const [subTitle, setSubTitle] = useState("");
  const createProject = useCreateProject();
  const [addingProject, setAddingProject] = useState(false);
  const titleInputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (task) {
      setTitleDraft(task.title);
      setNotesDraft(task.notes);
    }
  }, [task?.ref, task?.title, task?.notes]);

  // A half-typed project name doesn't follow you to another task.
  useEffect(() => setAddingProject(false), [taskRef]);

  const saveTitle = () => {
    if (!task) return;
    const trimmed = titleDraft.trim();
    if (trimmed && trimmed !== task.title) {
      update.mutate({ ref: task.ref, changes: { title: trimmed } });
    } else {
      setTitleDraft(task.title);
    }
  };

  const saveNotes = () => {
    if (!task) return;
    if (notesDraft !== task.notes) {
      update.mutate({ ref: task.ref, changes: { notes: notesDraft } });
    }
  };

  const onTitleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      titleInputRef.current?.blur();
    }
  };

  const onAddSubtask = (e: FormEvent) => {
    e.preventDefault();
    if (!task || !subTitle.trim()) return;
    create.mutate(
      { title: subTitle.trim(), notes: "", parent: task.ref },
      { onSuccess: () => setSubTitle("") },
    );
  };

  const open = Boolean(taskRef);

  return (
    <>
      <div className={`tasks-peek-backdrop${open ? " open" : ""}`} onClick={onClose} aria-hidden={!open} />
      <aside className={`tasks-peek${open ? " open" : ""}`} aria-label="Task details" aria-hidden={!open}>
        {taskRef && (
          <>
            <div className="tasks-peek-top">
              <span className="tasks-peek-ref">
                {taskRef}
                {task?.spec_path && (
                  <>
                    {" · "}
                    {task.spec_path.split("/").pop()?.replace(/\.md$/, "")}
                    {task.spec_section ? ` ${task.spec_section}` : ""}
                  </>
                )}
              </span>
              <button type="button" className="tasks-peek-close" onClick={onClose} aria-label="Close panel">
                ✕
              </button>
            </div>

            <div className="tasks-peek-body">
              {detail.isPending && !task && <p className="tasks-note">Loading task…</p>}
              {detail.isError && <p className="tasks-note tasks-error">Couldn’t load task.</p>}

              {task && (
                <>
                  {task.parent && (
                    <button type="button" className="tasks-peek-parent" onClick={() => onOpenRef(task.parent!)}>
                      ↳ Sub-item of {task.parent}
                    </button>
                  )}

                  <textarea
                    ref={titleInputRef}
                    className="tasks-peek-title"
                    rows={2}
                    maxLength={500}
                    aria-label="Task title"
                    value={titleDraft}
                    onChange={(e) => setTitleDraft(e.target.value)}
                    onBlur={saveTitle}
                    onKeyDown={onTitleKeyDown}
                  />

                  <div className="tasks-prop-table">
                    <div className="tasks-prop-key">Status</div>
                    <div className="tasks-prop-val">
                      {(["todo", "in_progress", "done", "dropped"] as TaskStatus[]).map((st) => (
                        <button
                          key={st}
                          type="button"
                          className={`tasks-prop-choice${task.status === st ? " active" : ""}`}
                          onClick={() => update.mutate({ ref: task.ref, changes: { status: st } })}
                        >
                          <span className={`tasks-st-pill ${st}`}>{STATUS_META[st].label}</span>
                        </button>
                      ))}
                    </div>

                    {!task.parent && (
                      <>
                        <div className="tasks-prop-key">Project</div>
                        <div className="tasks-prop-val">
                          <button
                            type="button"
                            className={`tasks-prop-choice${task.project === null ? " active" : ""}`}
                            onClick={() => update.mutate({ ref: task.ref, changes: { project: null } })}
                          >
                            General
                          </button>
                          {projects.map((p) => {
                            const color = projectColor(p);
                            return (
                              <button
                                key={p}
                                type="button"
                                className={`tasks-prop-choice${task.project === p ? " active" : ""}`}
                                onClick={() => update.mutate({ ref: task.ref, changes: { project: p } })}
                              >
                                {color && <span className="tasks-p-dot" style={{ background: color }} />}
                                {p}
                              </button>
                            );
                          })}
                          {addingProject ? (
                            <ProjectNameForm
                              label="New project"
                              onCancel={() => setAddingProject(false)}
                              onSave={async (name) => {
                                const made = await createProject.mutateAsync(name);
                                setAddingProject(false);
                                update.mutate({ ref: task.ref, changes: { project: made.name } });
                              }}
                            />
                          ) : (
                            <button type="button" className="tasks-prop-choice" onClick={() => setAddingProject(true)}>
                              + New project
                            </button>
                          )}
                        </div>
                      </>
                    )}
                  </div>

                  {!task.parent && (
                    <div className="tasks-peek-section">
                      <div className="tasks-peek-label">Sub-items</div>
                      <div className="tasks-peek-subs">
                        {task.subtasks.map((sub) => {
                          const closed = sub.status === "done" || sub.status === "dropped";
                          return (
                            <div key={sub.ref} className={`tasks-subrow${closed ? " is-done" : ""}`}>
                              <button
                                type="button"
                                className={`tasks-ring small ${sub.status}`}
                                aria-label={closed ? `Reopen ${sub.ref}` : `Complete ${sub.ref}`}
                                onClick={() => update.mutate({ ref: sub.ref, changes: { status: closed ? "todo" : "done" } })}
                              >
                                {sub.status === "done" ? <CheckIcon /> : null}
                              </button>
                              <button
                                type="button"
                                className="tasks-sub-link"
                                onClick={() => onOpenRef(sub.ref)}
                              >
                                {sub.title}
                              </button>
                            </div>
                          );
                        })}

                        <form className="tasks-peek-sub-form" onSubmit={onAddSubtask}>
                          <input
                            type="text"
                            maxLength={500}
                            placeholder="+ Add sub-item…"
                            value={subTitle}
                            onChange={(e) => setSubTitle(e.target.value)}
                          />
                        </form>
                      </div>
                    </div>
                  )}

                  <div className="tasks-peek-section">
                    <div className="tasks-peek-label">Notes</div>
                    <textarea
                      className="tasks-peek-notes"
                      placeholder="Write notes, context, or links…"
                      value={notesDraft}
                      onChange={(e) => setNotesDraft(e.target.value)}
                      onBlur={saveNotes}
                    />
                  </div>
                </>
              )}
            </div>
          </>
        )}
      </aside>
    </>
  );
}

function SearchIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <circle cx="11" cy="11" r="7" />
      <path d="M20 20l-3.5-3.5" />
    </svg>
  );
}

function ChevronRightIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden="true">
      <path d="M9 6l6 6-6 6" />
    </svg>
  );
}

function ChevronDownIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden="true">
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

function errorText(error: Error): string {
  return error instanceof ApiError ? error.detail : error.message;
}
