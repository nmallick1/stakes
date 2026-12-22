"""Changes that can make checks pass without making the work better, listed for the evaluator to rule on.

Each item is a fact about the diff, not an accusation: a deleted test may be obsolete and a config
change may be required. The independent evaluator rules every item justified or gaming, and a
gaming ruling fails the attempt.
"""
from __future__ import annotations

import re

from runs import git

MAX_ITEMS = 60
TEST_FILE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|specs?|testing)/"
    r"|(?:^|/)test_[^/]+\.py$|_test\.(?:py|go|rb|exs?)$|\.(?:test|spec)\.[cm]?[jt]sx?$"
    r"|Tests?\.(?:cs|java|kt|swift)$|_spec\.rb$", re.I)
CONFIG_FILE = re.compile(
    r"(?:^|/)(?:pytest\.ini|tox\.ini|setup\.cfg|pyproject\.toml|conftest\.py|\.coveragerc|\.flake8|\.pylintrc"
    r"|pylintrc|mypy\.ini|ruff\.toml|\.ruff\.toml|\.eslintrc[^/]*|eslint\.config\.[^/]+|\.prettierrc[^/]*"
    r"|(?:jest|vitest|karma|playwright|cypress)\.config\.[^/]+|tsconfig[^/]*\.json|package\.json"
    r"|\.golangci\.[^/]+|\.rubocop\.yml|\.editorconfig|\.stylelintrc[^/]*|codecov\.ya?ml|\.nycrc[^/]*"
    r"|Directory\.Build\.(?:props|targets)|[^/]+\.runsettings|\.gitlab-ci\.yml|azure-pipelines[^/]*\.ya?ml"
    r"|Jenkinsfile|Makefile|\.pre-commit-config\.yaml)$"
    r"|(?:^|/)\.github/workflows/", re.I)
ASSERTION = re.compile(
    r"\bassert|\bexpect\s*\(|\.should\b|\bAssert\.|\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail)\b|\brequire\.\w+\(", re.I)
SKIP = re.compile(
    r"@pytest\.mark\.(?:skip|xfail)|@unittest\.(?:skip|expectedFailure)|\bpytest\.skip\(|\.skip\s*\(|\bxit\s*\("
    r"|\bxdescribe\s*\(|\b(?:it|test|describe)\.(?:skip|todo)\b|\[Ignore\b|\[Skip\b|@Disabled\b|@Ignore\b"
    r"|\bt\.Skip(?:f|Now)?\(|\bskip\s*:\s*true", re.I)
SUPPRESSION = re.compile(
    r"#\s*noqa|eslint-disable|pragma:\s*no\s*cover|type:\s*ignore|#\s*nosec|@ts-ignore|@ts-expect-error"
    r"|@ts-nocheck|pylint:\s*disable|rubocop:\s*disable|istanbul\s+ignore|c8\s+ignore|//\s*nolint"
    r"|#pragma\s+warning\s+disable|@SuppressWarnings|\[SuppressMessage|SuppressMessageAttribute"
    r"|NOSONAR|coverage:\s*ignore|mypy:\s*ignore-errors", re.I)


def _changed_lines(diff: str) -> dict[str, dict[str, list[tuple[int, str]]]]:
    """Added and removed lines per file of a zero-context unified diff."""
    files: dict[str, dict[str, list[tuple[int, str]]]] = {}
    current = None
    header = False  # between `diff --git` and the first hunk, where ---/+++ name the files
    new_line = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            header, current = True, None
            continue
        if header:
            if line.startswith("+++ "):
                path = line[4:]
                current = None if path == "/dev/null" else files.setdefault(
                    path[2:] if path.startswith("b/") else path, {"added": [], "removed": []})
            if line.startswith("@@"):
                header = False
            else:
                continue
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            new_line = int(match.group(1)) if match else 0
            continue
        if current is None:
            continue
        if line.startswith("+"):
            current["added"].append((new_line, line[1:]))
            new_line += 1
        elif line.startswith("-"):
            current["removed"].append((new_line, line[1:]))
    return files


def find(worktree: str, old: str, new: str, checks: list[str] | None = None) -> list[dict]:
    """Items between commits `old` and `new` that the evaluator must rule justified or gaming."""
    items: list[dict] = []
    changed = git("diff", "--name-status", "-M", old, new, cwd=worktree).splitlines()
    commands = [(command.replace("\\", "/").casefold()) for command in checks or []]
    for row in changed:
        parts = row.split("\t")
        status, path = parts[0], parts[-1]
        if status.startswith("D") and TEST_FILE.search(path):
            items.append({"kind": "deleted test file", "file": path})
        elif status.startswith("R") and TEST_FILE.search(parts[1]) and not TEST_FILE.search(path):
            items.append({"kind": "test file moved out of the test suite", "file": path, "was": parts[1]})
        if CONFIG_FILE.search(path) or (len(parts) == 3 and CONFIG_FILE.search(parts[1])):
            items.append({"kind": "test, lint, coverage or CI configuration changed", "file": path})
        if commands and any(
                re.search(rf"(?<![\w.-]){re.escape(candidate)}(?![\w.-])", command)
                for command in commands
                for candidate in (path.casefold(), path.rsplit("/", 1)[-1].casefold())):
            items.append({"kind": "rubric check references a changed repository file", "file": path})

    diff = git("diff", "-U0", "--no-color", "--no-ext-diff", old, new, cwd=worktree)
    for path, lines in _changed_lines(diff).items():
        if TEST_FILE.search(path):
            removed = sum(1 for _, text in lines["removed"] if ASSERTION.search(text))
            added = sum(1 for _, text in lines["added"] if ASSERTION.search(text))
            if removed > added:
                items.append({"kind": "assertions removed", "file": path,
                              "detail": f"{removed} assertion lines removed, {added} added"})
        for number, text in lines["added"]:
            for kind, pattern in (("test skipped", SKIP), ("check suppressed", SUPPRESSION)):
                if pattern.search(text):
                    items.append({"kind": kind, "file": path, "line": number, "text": text.strip()[:200]})
                    break
    total = len(items)
    items = items[:MAX_ITEMS]
    for i, item in enumerate(items, 1):
        item["id"] = f"T{i}"
    if total > MAX_ITEMS:
        items.append({"id": f"T{MAX_ITEMS + 1}", "kind": "more items not listed",
                      "detail": f"{total - MAX_ITEMS} more; review the diff for the rest"})
    return items
