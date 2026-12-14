"""The Playground's plain-text file and edit formats. See app/agents/file_blocks.py."""

from app.agents.file_blocks import apply_edit, join_continuation, parse_reply


def test_parses_headed_files():
    text = (
        "Here you go.\n\n### data.ts\n```ts\nexport const n = 1;\n```\n\n"
        "### App.tsx\n```tsx\nimport { n } from './data';\nexport default function App() { return <b>{n}</b>; }\n```\nDone."
    )
    p = parse_reply(text)
    assert p.files == {
        "data.ts": "export const n = 1;",
        "App.tsx": "import { n } from './data';\nexport default function App() { return <b>{n}</b>; }",
    }
    assert not p.incomplete and p.edits == []


def test_header_variants():
    for header in ["## `App.tsx`", "**App.tsx**", "File: App.tsx", "### ./App.tsx"]:
        p = parse_reply(f"{header}\n```tsx\nx\n```")
        assert p.files == {"App.tsx": "x"}, header


def test_lone_block_gets_default_path():
    assert parse_reply("```tsx\nexport default function App(){}\n```").files == {
        "App.tsx": "export default function App(){}"
    }
    assert parse_reply("```html\n<!doctype html><p>hi</p>\n```").files == {"index.html": "<!doctype html><p>hi</p>"}
    assert parse_reply("```\n<svg></svg>\n```").files == {"graphic.svg": "<svg></svg>"}
    assert parse_reply("No code here.").files == {}


def test_cut_off_block_is_incomplete():
    p = parse_reply("### App.tsx\n```tsx\nexport default function App() {\n  return (")
    assert p.incomplete
    assert p.files["App.tsx"].endswith("return (")


def test_header_inside_code_is_code():
    text = "### doc.md\n```md\n# Title\n### notes.ts\nbody\n```"
    assert parse_reply(text).files == {"doc.md": "# Title\n### notes.ts\nbody"}


def test_parses_edits():
    text = (
        "### App.tsx\n<<<<<<< SEARCH\nconst a = 1;\n=======\nconst a = 2;\n>>>>>>> REPLACE\n"
        "<<<<<<< SEARCH\nfoo()\n=======\nbar()\n>>>>>>> REPLACE\n"
        "### New.tsx\n```tsx\nexport const X = 1;\n```"
    )
    p = parse_reply(text)
    assert [(e.path, e.search, e.replace) for e in p.edits] == [
        ("App.tsx", "const a = 1;", "const a = 2;"),
        ("App.tsx", "foo()", "bar()"),
    ]
    assert p.files == {"New.tsx": "export const X = 1;"}


def test_edits_inside_a_fence_and_cut_off():
    p = parse_reply("### App.tsx\n```tsx\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n```")
    assert [(e.search, e.replace) for e in p.edits] == [("a", "b")]
    assert parse_reply("### App.tsx\n<<<<<<< SEARCH\na\n=======\nb").incomplete


def test_apply_edit_exact_and_ambiguous():
    src = "a\nb\nc\nb"
    assert apply_edit(src, "a\nb", "A\nB") == "A\nB\nc\nb"
    assert apply_edit(src, "b", "x") is None  # two matches
    assert apply_edit(src, "zzz", "x") is None
    assert apply_edit(src, "", "x") is None


def test_apply_edit_ignores_line_numbers_and_whitespace():
    src = "function App() {\n    const n = 1;\n    return n;\n}"
    assert apply_edit(src, "2: const n = 1;\n3: return n;", "const n = 2;\nreturn n;") == (
        "function App() {\n    const n = 2;\n    return n;\n}"
    )
    # Search written less indented than the file: replace is re-indented to match.
    assert apply_edit(src, "const n = 1;", "const n = 3;\nconst m = 4;") == (
        "function App() {\n    const n = 3;\n    const m = 4;\n    return n;\n}"
    )


def test_join_continuation_drops_repeats_and_fences():
    prev = "### App.tsx\n```tsx\nconst a = 1;\nconst b = [1, 2,"
    # Repeats the partial line in full.
    assert join_continuation(prev, "const b = [1, 2, 3];\n```") == (
        "### App.tsx\n```tsx\nconst a = 1;\nconst b = [1, 2, 3];\n```"
    )
    # Re-opens the fence and repeats a whole line.
    assert join_continuation(prev, "```tsx\nconst a = 1;\nconst b = [1, 2, 3];\n```") == (
        "### App.tsx\n```tsx\nconst a = 1;\nconst b = [1, 2, 3];\n```"
    )
    # Picks up mid-line.
    assert join_continuation(prev, " 3];\n```") == "### App.tsx\n```tsx\nconst a = 1;\nconst b = [1, 2, 3];\n```"
    # Cut at a line end, continues with new lines.
    assert join_continuation("```tsx\na\n", "b\n```") == "```tsx\na\nb\n```"
