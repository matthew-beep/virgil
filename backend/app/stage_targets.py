"""What a turn would put on the stage: picked by code from the tool calls that
succeeded, never named by the model, so a ref it made up can't open (Core
Model §5.2).

`stage_target` reads tool steps in either form, a `tool_call` event during the
turn or a `kind: "tool"` decision_log row after it: both have name, args, ok
and result. The turn turns the target into a `ui_action` (open if a decision
said `show`, else offer); nothing here looks at `show`.

Each kind of target says which tools produce it and whether the frontend can
render it yet, so a new panel (a task, a workspace, health) is one entry.
"""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# The same shape as the frontend's Target (frontend/components/stage/targets.ts):
# {"ref": "D-2"}, or {"list": "tasks", "project": ..., "status": [...]}.
Target = dict[str, Any]

_REF = re.compile(r"^[A-Z]{1,3}-[1-9]\d*$")


def _ref(prefix: str) -> Callable[[dict, Any], Target | None]:
    """The ref the tool returned, if it's a well-formed one of this kind. From
    the result, not the arguments: "2" or a title can go in, the result says
    which object it was, and that it exists and is the caller's."""

    def target(args: dict, result: Any) -> Target | None:
        ref = result.get("ref") if isinstance(result, dict) else None
        if isinstance(ref, str) and _REF.match(ref) and ref.startswith(f"{prefix}-"):
            return {"ref": ref}
        return None

    return target


def _created_task(args: dict, result: Any) -> Target | None:
    """create_tasks makes up to several: a target only when it made one."""
    made = result.get("tasks") if isinstance(result, dict) else None
    if isinstance(made, list) and len(made) == 1:
        return _ref("T")(args, made[0])
    return None


def _task_list(args: dict, result: Any) -> Target | None:
    """The list as asked for: only the project and status filters carry over."""
    target: Target = {"list": "tasks"}
    if isinstance(args.get("project"), str) and args["project"]:
        target["project"] = args["project"]
    if isinstance(args.get("status"), list) and args["status"]:
        target["status"] = args["status"]
    return target


@dataclass(frozen=True)
class Kind:
    # The frontend has a renderer for it (frontend/components/stage/renderers.tsx).
    renderable: bool
    # Tool name → (is it a write, the target from its args and result).
    tools: dict[str, tuple[bool, Callable[[dict, Any], Target | None]]]


KINDS: dict[str, Kind] = {
    "diagram": Kind(
        renderable=True,
        tools={
            "read_diagram": (False, _ref("D")),
            "create_diagram": (True, _ref("D")),
            "edit_diagram": (True, _ref("D")),
        },
    ),
    # Renderable once the stage has task panels (T-75).
    "task": Kind(
        renderable=False,
        tools={
            "get_task": (False, _ref("T")),
            "update_task": (True, _ref("T")),
            "create_tasks": (True, _created_task),
        },
    ),
    "task_list": Kind(renderable=False, tools={"list_tasks": (False, _task_list)}),
}

# Tool name → its kind's entry, for the renderable kinds only.
_SOURCES = {
    name: source for kind in KINDS.values() if kind.renderable for name, source in kind.tools.items()
}


def stage_target(steps: Iterable[Mapping[str, Any]]) -> Target | None:
    """The one thing this turn's tool calls would put on the stage, or None.

    Failed calls don't count, nor kinds the stage can't show yet. A write beats
    a read (the diagram just made, not the list read before it), and among
    those the latest wins. `steps` are in the order they ran; anything that
    isn't a tool step is skipped.
    """
    latest: dict[bool, Target] = {}
    for step in steps:
        if step.get("kind", "tool") != "tool" or step.get("ok") is not True:
            continue
        source = _SOURCES.get(step.get("name"))
        if source is None:
            continue
        write, target_of = source
        args = step.get("args") if isinstance(step.get("args"), dict) else {}
        if (target := target_of(args, step.get("result"))) is not None:
            latest[write] = target
    return latest.get(True) or latest.get(False)
