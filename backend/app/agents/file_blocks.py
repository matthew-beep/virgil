"""Plain-text file formats the Playground model writes (docs/specs/agents/Coding Agent.md).

Code never travels inside JSON: the model writes files as

    ### App.tsx
    ```tsx
    ...code...
    ```

and edits as search/replace blocks under the same header:

    ### App.tsx
    <<<<<<< SEARCH
    ...exact existing lines...
    =======
    ...new lines...
    >>>>>>> REPLACE

Everything here is pure: parse text, join cut-off replies, apply edits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# A file header: `### App.tsx`, `## `data.ts``, `**App.tsx**`, `File: App.tsx`.
_PATH = r"[\w./-]+\.(?:tsx|ts|jsx|js|mjs|html|htm|svg|md|markdown|json|css)"
_HEADER = re.compile(
    rf"^[ \t]*(?:#{{1,6}}[ \t]*|\*\*[ \t]*|(?:file|path)[ \t]*:[ \t]*)`?({_PATH})`?(?:[ \t]*\*\*)?[ \t]*:?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_FENCE_OPEN = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([\w+#.-]*)[^\n]*$", re.MULTILINE)
_SEARCH = re.compile(r"^[ \t]*<{5,}[ \t]*SEARCH[ \t]*$", re.MULTILINE)
_DIVIDER = re.compile(r"^[ \t]*={5,}[ \t]*$", re.MULTILINE)
_REPLACE = re.compile(r"^[ \t]*>{5,}[ \t]*REPLACE[ \t]*$", re.MULTILINE)
_LINE_NO = re.compile(r"^\s*\d+[:|]\s?")

# Where a lone unlabeled block goes, by its fence language.
_DEFAULT_PATH = {
    "tsx": "App.tsx",
    "jsx": "App.tsx",
    "react": "App.tsx",
    "typescript": "App.tsx",
    "ts": "App.tsx",
    "javascript": "App.tsx",
    "js": "App.tsx",
    "html": "index.html",
    "htm": "index.html",
    "svg": "graphic.svg",
    "xml": "graphic.svg",
    "md": "doc.md",
    "markdown": "doc.md",
}


@dataclass
class Edit:
    path: str
    search: str
    replace: str


@dataclass
class Parsed:
    """What one reply contained."""

    # Whole files (created or replaced).
    files: dict[str, str] = field(default_factory=dict)
    # Search/replace edits, in order.
    edits: list[Edit] = field(default_factory=list)
    # The reply stopped inside a code block or an edit block (cut off).
    incomplete: bool = False


def parse_reply(text: str) -> Parsed:
    """Split a reply into whole files and search/replace edits.

    Each `### path` header owns the text up to the next header. Inside it, a
    search/replace block is an edit; otherwise the first fenced block is the
    file. A reply with no headers but one fenced block is treated as the
    default file for its language (App.tsx, index.html, ...).
    """
    out = Parsed()
    headers = list(_HEADER.finditer(text))
    # Headers that appear inside a code block are code, not headers.
    headers = [h for h in headers if not _inside_fence(text, h.start())]

    if not headers:
        block = _first_fence(text)
        if block is not None:
            lang, code, closed = block
            path = _DEFAULT_PATH.get(lang.lower())
            if path is None and lang == "":
                path = _guess_path(code)
            if path:
                out.files[path] = code
                out.incomplete = not closed
        return out

    for i, h in enumerate(headers):
        path = h.group(1).lstrip("./")
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        section = text[h.end() : end]
        if _SEARCH.search(section):
            edits, incomplete = _parse_edits(path, section)
            out.edits.extend(edits)
            out.incomplete = out.incomplete or incomplete
            continue
        block = _first_fence(section)
        if block is None:
            continue
        _, code, closed = block
        out.files[path] = code
        if not closed:
            out.incomplete = True
    return out


def _guess_path(code: str) -> str | None:
    head = code.lstrip()[:200].lower()
    if head.startswith("<!doctype") or head.startswith("<html"):
        return "index.html"
    if head.startswith("<svg"):
        return "graphic.svg"
    if re.search(r"export\s+default|from\s+['\"]react['\"]", code):
        return "App.tsx"
    return None


def _first_fence(text: str) -> tuple[str, str, bool] | None:
    """(lang, code, closed) for the first fenced block in `text`."""
    m = _FENCE_OPEN.search(text)
    if not m:
        return None
    fence = m.group(1)
    start = m.end() + 1 if m.end() < len(text) else m.end()
    close = re.compile(rf"^[ \t]*{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$", re.MULTILINE).search(text, start)
    if close:
        code = text[start : close.start()]
        return m.group(2), code[:-1] if code.endswith("\n") else code, True
    return m.group(2), text[start:], False


def _inside_fence(text: str, pos: int) -> bool:
    """Is `pos` inside a fenced code block that opened before it?"""
    inside = False
    fence = ""
    for m in re.finditer(r"^[ \t]*(`{3,}|~{3,})", text[:pos], re.MULTILINE):
        tok = m.group(1)
        if not inside:
            inside, fence = True, tok
        elif tok[0] == fence[0] and len(tok) >= len(fence):
            inside = False
    return inside


def _parse_edits(path: str, section: str) -> tuple[list[Edit], bool]:
    edits: list[Edit] = []
    pos = 0
    while True:
        s = _SEARCH.search(section, pos)
        if not s:
            return edits, False
        d = _DIVIDER.search(section, s.end())
        if not d:
            return edits, True
        r = _REPLACE.search(section, d.end())
        if not r:
            return edits, True
        search = _strip_block(section[s.end() : d.start()])
        replace = _strip_block(section[d.end() : r.start()])
        edits.append(Edit(path, search, replace))
        pos = r.end()


def _strip_block(chunk: str) -> str:
    """The lines between two markers, without the newline after the opening
    marker and before the closing one."""
    if chunk.startswith("\n"):
        chunk = chunk[1:]
    if chunk.endswith("\n"):
        chunk = chunk[:-1]
    return chunk


def join_continuation(previous: str, continuation: str) -> str:
    """Join a cut-off reply and the model's continuation of it.

    The model is asked to continue from exactly where it stopped, but often
    repeats a few lines, or re-opens the code fence. Both are dropped.
    """
    cont = continuation
    # A repeated header, then a re-opened fence, at the very start.
    first, _, rest = cont.lstrip("\n").partition("\n")
    if _HEADER.fullmatch(first) and _inside_fence(previous, len(previous)):
        cont = rest
    m = re.match(r"^\s*(`{3,}|~{3,})[\w+#.-]*[^\n]*\n", cont)
    if m and _inside_fence(previous, len(previous)):
        cont = cont[m.end() :]

    # The cut is usually mid-line: the last partial line of `previous` is redone.
    prev_lines = previous.split("\n")
    cont_lines = cont.split("\n")
    # Longest overlap of previous' tail with the continuation's head (whole lines).
    best = 0
    for k in range(min(len(prev_lines), len(cont_lines), 40), 0, -1):
        tail = [ln.strip() for ln in prev_lines[-k:]]
        head = [ln.strip() for ln in cont_lines[:k]]
        # The last previous line may be partial: it only needs to be a prefix.
        if tail[:-1] == head[:-1] and head[-1].startswith(tail[-1]) and any(tail):
            best = k
            break
    if best:
        return "\n".join(prev_lines[:-best] + cont_lines)
    # The partial last line continues on the same line.
    if not previous.endswith("\n") and cont_lines and prev_lines[-1].strip():
        return previous + cont
    return previous + ("" if previous.endswith("\n") else "\n") + cont


def apply_edit(content: str, search: str, replace: str) -> str | None:
    """`content` with `search` replaced by `replace`, or None if `search`
    doesn't match exactly one place.

    Tries, in order: an exact match; then with `N: ` line-number prefixes
    removed from `search` (copied from read output); then line by line with
    leading/trailing whitespace ignored, keeping `replace` re-indented to the
    matched lines.
    """
    if not search.strip():
        return None

    for candidate in _search_variants(search):
        if content.count(candidate) == 1:
            idx = content.index(candidate)
            return content[:idx] + _reindent_tail(content, idx, candidate, replace) + content[idx + len(candidate) :]

    # Line-by-line, whitespace-insensitive.
    lines = content.split("\n")
    for candidate in _search_variants(search):
        want = [ln.strip() for ln in candidate.split("\n")]
        # Drop blank lines at the edges of the search: they rarely match exactly.
        while want and not want[0]:
            want.pop(0)
        while want and not want[-1]:
            want.pop()
        if not want:
            continue
        n = len(want)
        hits = [i for i in range(len(lines) - n + 1) if [ln.strip() for ln in lines[i : i + n]] == want]
        if len(hits) != 1:
            continue
        i = hits[0]
        indent = _indent_delta(lines[i], candidate.split("\n"), want[0])
        new = [indent + ln if ln.strip() else ln for ln in replace.split("\n")] if replace else []
        return "\n".join(lines[:i] + new + lines[i + n :])
    return None


def _reindent_tail(content: str, idx: int, search: str, replace: str) -> str:
    """An exact match that starts after a line's indentation (the model left
    the indent off its first line): indent the replace's later lines by the
    same amount, unless the search's own later lines already carry it."""
    line_start = content.rfind("\n", 0, idx) + 1
    prefix = content[line_start:idx]
    if not prefix or prefix.strip() or "\n" not in replace:
        return replace
    later = [ln for ln in search.split("\n")[1:] if ln.strip()]
    if later and min(len(ln) - len(ln.lstrip()) for ln in later) >= len(prefix):
        return replace
    first, *rest = replace.split("\n")
    return "\n".join([first] + [prefix + ln if ln.strip() else ln for ln in rest])


def _search_variants(search: str) -> list[str]:
    variants = [search]
    lines = search.split("\n")
    if all(_LINE_NO.match(ln) or not ln.strip() for ln in lines) and any(_LINE_NO.match(ln) for ln in lines):
        variants.append("\n".join(_LINE_NO.sub("", ln, count=1) for ln in lines))
    return variants


def _indent_delta(matched_first: str, search_lines: list[str], first_wanted: str) -> str:
    """Extra indentation to add to `replace` lines: how much deeper the file's
    first matched line is than the search's first line."""
    file_indent = matched_first[: len(matched_first) - len(matched_first.lstrip())]
    for ln in search_lines:
        if ln.strip() == first_wanted:
            search_indent = ln[: len(ln) - len(ln.lstrip())]
            if file_indent.startswith(search_indent):
                return file_indent[len(search_indent) :]
            return ""
    return ""
