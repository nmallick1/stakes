"""Private Markdown memory with progressive disclosure.

~/.stakes/memory/
    index.md                      generated: what exists and the top lessons, read at every run start
    general.md                    lessons that apply to all work
    projects/<repo-slug>.md       lessons for one repository (keyed by normalized Git remote)

A lesson line:  - [human|checks|evaluator] YYYY-MM-DD <lesson>
Human feedback always ranks above other lessons.
"""
from __future__ import annotations

import re
from pathlib import Path

import profiles
import state

SOURCES = ("human", "checks", "evaluator")
INDEX_TOP = 10
LINE = re.compile(r"^- \[(human|checks|evaluator)\] (\d{4}-\d{2}-\d{2}) (.+)$")


def root() -> Path:
    return state.home() / "memory"


def slug(repo: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-")[:100] or "unknown"


def file_for(repo: str | None) -> Path:
    return root() / "projects" / f"{slug(repo)}.md" if repo else root() / "general.md"


def context_file(scope: str, record: dict) -> Path:
    if scope == "profile":
        name = record.get("profile")
        if not name:
            raise ValueError("this run has no professional profile")
        return root() / "profiles" / profiles.path_for(name).name
    if scope == "task":
        while record.get("restarted_from"):
            record = state.get_run(record["restarted_from"])
        return root() / "tasks" / f"{record['id']}.md"
    raise ValueError("context memory scope must be profile or task")


def _rank(items: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Human lessons first, newest first within each source."""
    return sorted(sorted(items, key=lambda x: x[1], reverse=True), key=lambda x: x[0] != "human")


def lessons(path: Path) -> list[tuple[str, str, str]]:
    if not path.exists():
        return []
    return _rank([m.groups() for line in path.read_text(encoding="utf-8").splitlines() if (m := LINE.match(line))])


def _render(title: str, items: list[tuple[str, str, str]]) -> str:
    return f"# {title}\n\n" + "".join(f"- [{s}] {d} {t}\n" for s, d, t in items)


def add(lesson: str, source: str, repo: str | None, *, path: Path | None = None) -> Path:
    lesson = " ".join(lesson.split())
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    if not lesson:
        raise ValueError("the lesson is empty")
    path = path or file_for(repo)
    with state.locked(path):
        items = lessons(path)
        existing = next((item for item in items if item[2].lower() == lesson.lower()), None)
        if existing:
            if source != "human" or existing[0] == "human":
                return path
            items.remove(existing)
        items = _rank(items + [(source, state.now()[:10], lesson)])
        state.atomic_write(path, _render(f"Lessons: {repo or path.stem}", items))
    _rebuild_index()
    return path


def _rebuild_index() -> None:
    index = root() / "index.md"
    with state.locked(index):
        parts = ["# stakes memory\n\nRead the files below only when relevant. Human lessons come first.\n"]
        for path in [root() / "general.md", *sorted((root() / "projects").glob("*.md")),
                     *sorted((root() / "profiles").glob("*.md")), *sorted((root() / "tasks").glob("*.md"))]:
            items = lessons(path)
            if not items:
                continue
            humans = sum(1 for s, _, _ in items if s == "human")
            parts.append(f"\n## {path.relative_to(root()).as_posix()} ({len(items)} lessons, {humans} from you)\n")
        state.atomic_write(index, "".join(parts))


def show(repo: str | None, record: dict | None = None) -> str:
    """Show the index and top lessons across applicable scopes, human feedback first."""
    index = root() / "index.md"
    out = [index.read_text(encoding="utf-8") if index.exists() else "# stakes memory\n\n(no lessons yet)\n"]
    scopes = [("This repository", file_for(repo))] if repo else []
    if record:
        scopes.insert(0, ("This task", context_file("task", record)))
        if record.get("profile"):
            scopes.insert(1, ("This professional", context_file("profile", record)))
    scopes.append(("All work", file_for(None)))
    top = [(title, path, lessons(path)[:INDEX_TOP]) for title, path in scopes]
    for source in SOURCES:
        for title, path, items in top:
            texts = [text for kind, _, text in items if kind == source]
            if texts:
                out.append(f"\n## {source.title()} lessons: {title}  (full list: {path})\n")
                out.extend(f"- [{source}] {text}\n" for text in texts)
    return "".join(out)
