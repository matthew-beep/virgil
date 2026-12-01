"""The GitHub tools' shaping and errors, on hand-made GitHub responses: no network.
See docs/specs/agents/"GitHub Agent.md" §4 and §8."""

from types import SimpleNamespace

import pytest

from app.tools.github import changes, client, code


# ---- client ----


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setattr(client, "get_settings", lambda: SimpleNamespace(github_default_owner="matthew-beep"))


def test_bare_repo_name_gets_default_owner(settings):
    assert client.full_name("virgil") == "matthew-beep/virgil"
    assert client.full_name("octocat/Hello-World") == "octocat/Hello-World"
    assert client.full_name("https://github.com/octocat/Hello-World/") == "octocat/Hello-World"


def test_repo_name_with_spaces_is_refused(settings):
    with pytest.raises(client.GitHubError, match="isn't a repo"):
        client.full_name("my repo")


@pytest.mark.parametrize("repo", ["..", "octocat/..", "./virgil"])
def test_dot_segments_in_repo_name_are_refused(settings, repo):
    with pytest.raises(client.GitHubError, match="isn't a repo"):
        client.full_name(repo)


# Model-chosen values go into URL paths (Bugs and Issues B3).
@pytest.mark.parametrize(
    ("value", "slashes", "expected"),
    [
        ("main", False, "main"),
        ("abc123", False, "abc123"),
        ("x?ref=evil", False, "x%3Fref%3Devil"),
        ("a#b", False, "a%23b"),
        ("feature/x", False, "feature%2Fx"),
        ("feature/x", True, "feature/x"),
        ("app/my file.py", True, "app/my%20file.py"),
        (".github/workflows/ci.yml", True, ".github/workflows/ci.yml"),
    ],
)
def test_url_part_encodes(value, slashes, expected):
    assert client.url_part(value, slashes=slashes) == expected


@pytest.mark.parametrize("value", ["..", ".", "", "a/../b", "a//b"])
def test_url_part_refuses_dot_and_empty_segments(value):
    with pytest.raises(client.GitHubError, match="isn't a valid"):
        client.url_part(value, slashes=True)


@pytest.mark.parametrize(
    ("status", "headers", "body", "expected"),
    [
        (200, {}, "", None),
        (404, {}, "Not Found", "virgil not found, or the token can't see it"),
        (401, {}, "Bad credentials", "GitHub token missing or invalid"),
        (403, {"retry-after": "30"}, "secondary rate limit", "GitHub rate limit: retry in 30 s"),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "x"}, "", "GitHub rate limit reached until later"),
        (403, {}, "Resource not accessible", "GitHub refused: Resource not accessible"),
        (422, {}, "Validation Failed", "GitHub rejected the request: Validation Failed"),
        (502, {}, "", "GitHub error 502"),
    ],
)
def test_error_messages(status, headers, body, expected):
    assert client.error_message(status, headers, body, "virgil") == expected


# ---- get_file ----


def test_slice_lines_numbers_and_says_how_to_read_on():
    text = "\n".join(f"line {n}" for n in range(1, 301))
    out = code.slice_lines(text)
    assert out["start_line"] == 1
    assert out["end_line"] == code.FILE_MAX_LINES
    assert out["total_lines"] == 300
    assert out["lines"].splitlines()[0] == "  1  line 1"
    assert f"start_line={code.FILE_MAX_LINES + 1}" in out["more"]


def test_slice_lines_range_within_limits_has_no_more():
    text = "\n".join(f"line {n}" for n in range(1, 301))
    out = code.slice_lines(text, 10, 12)
    assert out["lines"] == "10  line 10\n11  line 11\n12  line 12"
    assert "more" not in out


def test_slice_lines_stops_at_the_character_cap():
    text = "\n".join("x" * 250 for _ in range(100))
    out = code.slice_lines(text)
    assert len(out["lines"]) <= code.FILE_MAX_CHARS
    assert out["end_line"] < 100
    assert "more" in out


def test_slice_lines_cuts_very_long_lines():
    out = code.slice_lines("a" * 5000)
    assert out["lines"].endswith(" …")
    assert len(out["lines"]) < code.LINE_MAX_CHARS + 20


def test_slice_lines_past_the_end():
    out = code.slice_lines("one\ntwo", 9)
    assert out["lines"] == ""
    assert "past the end" in out["note"]


def test_directory_listing_is_recognised():
    assert code._is_directory_listing('[{"type": "file", "name": "a.py"}]')
    assert not code._is_directory_listing("[1, 2, 3]")
    assert not code._is_directory_listing("import os")


# ---- get_tree ----


def _tree(*paths, truncated=False):
    return {"tree": [{"type": "blob", "path": p} for p in paths] + [{"type": "tree", "path": "app"}], "truncated": truncated}


def test_tree_filters_by_path_and_skips_binary_files():
    data = _tree("app/main.py", "app/static/logo.png", "app/x.py", "apple.py", "README.md")
    out = code.shape_tree(data, "o/r", "app", "HEAD")
    assert out["files"].splitlines() == ["app/main.py", "app/x.py"]
    assert out["binary_skipped"] == 1


def test_tree_of_only_binary_files_says_so():
    out = code.shape_tree(_tree("public/a.mp4", "public/b.png"), "o/r", "public", "HEAD")
    assert out["files"] == ""
    assert out["note"].startswith("Only binary files here (2")


def test_tree_caps_paths_and_says_so():
    data = _tree(*(f"src/f{n}.py" for n in range(code.TREE_MAX_PATHS + 5)), truncated=True)
    out = code.shape_tree(data, "o/r", "", "HEAD")
    assert len(out["files"].splitlines()) == code.TREE_MAX_PATHS
    assert out["more"].startswith("5 more files")
    assert "github_truncated" in out


def test_tree_missing_folder_explains():
    out = code.shape_tree(_tree("a.py"), "o/r", "nope", "HEAD")
    assert out["files"] == ""
    assert "No files under 'nope'" in out["note"]


# ---- get_repo, list_repos ----


def test_repo_keeps_the_useful_fields_and_starts_the_readme():
    meta = {"full_name": "o/r", "description": "d", "default_branch": "main", "language": "Python",
            "pushed_at": "2026-11-08T23:30:53Z", "private": True, "open_issues_count": 2, "node_id": "x", "owner": {}}
    readme = "\n".join(f"r{n}" for n in range(100))
    out = code.shape_repo(meta, readme)
    assert out["pushed"] == "2026-11-08"
    assert "node_id" not in out and "owner" not in out
    assert len(out["readme"].splitlines()) == code.README_LINES
    assert out["readme_more"].startswith("40 more lines")
    assert code.shape_repo(meta, None)["readme"] is None


def test_repos_are_trimmed():
    out = code.shape_repos([{"full_name": "o/r", "description": None, "language": "Go", "pushed_at": "2026-01-02T00:00:00Z", "private": False, "id": 1}])
    assert out == {"repos": [{"repo": "o/r", "description": None, "language": "Go", "pushed": "2026-01-02", "private": False}]}


# ---- search_code ----


def test_search_is_case_insensitive_plain_text_with_line_numbers():
    texts = {"b.py": "x = 1\ndef Gather_Evidence():\n    pass", "a.py": "gather_evidence()"}
    out = code.search_texts(texts, "gather_evidence", "", "o/r", "HEAD")
    assert out["matches"].splitlines() == ["a.py:1: gather_evidence()", "b.py:2: def Gather_Evidence():"]
    assert out["total_matches"] == 2
    assert out["files_matched"] == 2


def test_search_respects_path_and_caps_matches():
    texts = {"src/a.py": "\n".join("hit" for _ in range(50)), "docs/b.md": "hit"}
    out = code.search_texts(texts, "hit", "src", "o/r", "HEAD")
    assert out["total_matches"] == 50
    assert len(out["matches"].splitlines()) == code.SEARCH_MAX_MATCHES
    assert out["more"].startswith("20 more matches")


def test_search_with_no_matches_says_what_to_try():
    out = code.search_texts({"a.py": "nothing here"}, "missing", "", "o/r", "HEAD")
    assert out["matches"] == ""
    assert "plain text" in out["note"]


@pytest.mark.parametrize(("path", "binary"), [("a.png", True), ("x/Model.GGUF", True), ("a.py", False), ("Makefile", False), (".env", False)])
def test_binary_paths(path, binary):
    assert code.is_binary_path(path) is binary


# ---- changes ----


def _commit(sha, message, date="2026-11-08T23:30:53Z", parents=("p" * 40,)):
    return {"sha": sha * 40 if len(sha) == 1 else sha, "commit": {"message": message, "author": {"name": "Matthew", "date": date}},
            "parents": [{"sha": p} for p in parents]}


def test_commits_one_line_each_with_the_oldest_parent():
    out = changes.shape_commits([_commit("a", "Newest\n\nbody"), _commit("b", "Oldest", parents=("c" * 40,))], "o/r", None, 20)
    assert out["commits"].splitlines() == ["aaaaaaa  2026-11-08 23:30  Matthew: Newest", "bbbbbbb  2026-11-08 23:30  Matthew: Oldest"]
    assert out["oldest_parent"] == "ccccccc"
    assert "more" not in out


def test_commits_at_the_limit_say_there_may_be_more():
    out = changes.shape_commits([_commit("a", "x"), _commit("b", "y")], "o/r", "main", 2)
    assert "There may be more" in out["more"]


def test_files_rank_biggest_first_and_cap_patches():
    big = "\n".join(f"+line {n}" for n in range(200))
    files = [
        {"filename": "small.py", "status": "modified", "additions": 1, "deletions": 1, "changes": 2, "patch": "-a\n+b"},
        {"filename": "big.py", "status": "added", "additions": 200, "deletions": 0, "changes": 200, "patch": big},
        {"filename": "logo.png", "status": "added", "additions": 0, "deletions": 0, "changes": 0},
        {"filename": "new.py", "previous_filename": "old.py", "status": "renamed", "additions": 0, "deletions": 0, "changes": 0},
    ]
    out = changes.shape_files(files)
    assert out["files"].splitlines()[0] == "A +200 -0  big.py"
    assert "R +0 -0  old.py → new.py" in out["files"]
    assert [p["path"] for p in out["patches"]] == ["big.py", "small.py"]
    assert len(out["patches"][0]["patch"].splitlines()) == changes.PATCH_LINES_PER_FILE
    assert out["patches"][0]["more"].startswith("120 more patch lines")


def test_patch_total_budget_leaves_the_rest_out():
    patch = "\n".join("+x" for _ in range(changes.PATCH_LINES_PER_FILE))
    files = [{"filename": f"f{n}.py", "status": "modified", "changes": 100 - n, "patch": patch} for n in range(8)]
    out = changes.shape_files(files)
    assert sum(len(p["patch"].splitlines()) for p in out["patches"]) == changes.PATCH_LINES_TOTAL
    assert out["patches_left_out"].startswith("3 smaller files")


def test_patch_character_budget_holds_with_long_lines():
    prose = "\n".join("+" + "word " * 100 for _ in range(60))
    files = [{"filename": f"doc{n}.md", "status": "added", "changes": 60, "patch": prose} for n in range(5)]
    out = changes.shape_files(files)
    assert sum(len(p["patch"]) for p in out["patches"]) <= changes.PATCH_CHARS_TOTAL
    assert all(len(line) <= changes.PATCH_LINE_MAX_CHARS + 2 for p in out["patches"] for line in p["patch"].splitlines())
    assert "patches_left_out" in out


def test_compare_lists_newest_first():
    data = {"status": "ahead", "ahead_by": 2, "behind_by": 0, "total_commits": 2,
            "commits": [_commit("a", "first"), _commit("b", "second")], "files": []}
    out = changes.shape_compare(data, "o/r", "main", "dev")
    assert out["commits"].splitlines()[0].startswith("bbbbbbb")
    assert out["ahead_by"] == 2


@pytest.mark.parametrize(
    ("status", "ahead", "behind", "expected"),
    [
        ("behind", 0, 7, "decision-step has no commits that main doesn't; main is 7 commits ahead of it. To see those, compare with base=decision-step and head=main"),
        ("identical", 0, 0, "main and decision-step are identical"),
        ("ahead", 3, 0, "decision-step has 3 commits that main doesn't; these and their changes are listed"),
        ("diverged", 2, 5, "decision-step has 2 commits main doesn't, and is missing 5 of main's (they've diverged)"),
    ],
)
def test_compare_says_what_the_counts_mean(status, ahead, behind, expected):
    assert changes.compare_note(status, ahead, behind, "main", "decision-step") == expected


def test_branches_default_first_with_short_shas():
    data = [{"name": "zeta", "commit": {"sha": "b" * 40}}, {"name": "main", "commit": {"sha": "a" * 40}},
            {"name": "agent-loop", "commit": {"sha": "c" * 40}}]
    out = changes.shape_branches(data, "o/r", "main")
    assert out["branches"].splitlines() == ["main  aaaaaaa  (default)", "agent-loop  ccccccc", "zeta  bbbbbbb"]
    assert out["count"] == 3


def test_dates_become_full_timestamps():
    assert changes._timestamp("2026-11-01") == "2026-11-01T00:00:00Z"
    assert changes._timestamp("2026-11-01T12:00:00Z") == "2026-11-01T12:00:00Z"
    assert changes._timestamp(None) is None
