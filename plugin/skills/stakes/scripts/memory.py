"""Private Markdown memory with progressive disclosure.

~/.stakes/memory/
    index.md                      generated: what exists and the top lessons, read at every run start
    general.md                    lessons that apply to all work
    projects/<repo-slug>.md       lessons for one repository (keyed by normalized Git remote)

A lesson line:  - [human|checks|evaluator] YYYY-MM-DD <lesson>
Human feedback always ranks above other lessons. A lesson's ID is derived from its text, so it stays
the same however the file is reordered, and `edit` changes or removes a lesson in place.
"""
from __future__ import annotations

import hashlib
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


def lesson_id(text: str) -> str:
    return hashlib.sha1(" ".join(text.split()).lower().encode("utf-8")).hexdigest()[:6]


def _render(title: str, items: list[tuple[str, str, str]]) -> str:
    return f"# {title}\n\n" + "".join(f"- [{s}] {d} {t}\n" for s, d, t in items)


def _title(path: Path) -> str:
    if path.exists():
        first = path.read_text(encoding="utf-8").splitlines()[:1]
        if first and first[0].startswith("# "):
            return first[0][2:]
    return f"Lessons: {path.stem}"


def _files() -> list[Path]:
    return [root() / "general.md", *sorted((root() / "projects").glob("*.md")),
            *sorted((root() / "profiles").glob("*.md")), *sorted((root() / "tasks").glob("*.md"))]


SCOPE_OF_DIR = {"projects": "project", "profiles": "profile", "tasks": "task"}


def _scope_of(path: Path) -> str:
    return SCOPE_OF_DIR.get(path.parent.name, "general")


def scopes(repo: str | None, record: dict | None = None) -> list[tuple[str, Path]]:
    """The memory files that apply to a run (or a repository), most specific first."""
    found = [("task", context_file("task", record))] if record else []
    if record and record.get("profile"):
        found.append(("profile", context_file("profile", record)))
    if repo:
        found.append(("project", file_for(repo)))
    return found + [("general", file_for(None))]


def edit(lesson: str, *, text: str | None = None, remove: bool = False,
         within: list[tuple[str, Path]] | None = None, scope: str | None = None) -> dict:
    """Change or remove one lesson in place. The changed lesson is the user's, so it becomes human.

    `within` limits the search to one run's memory files; `scope` picks one of them when the same
    lesson is saved in more than one place.
    """
    if remove == (text is not None):
        raise ValueError("give either a new lesson text or remove")
    if text is not None:
        text = " ".join(text.split())
        if not text:
            raise ValueError("the lesson is empty")
    lesson = lesson.strip().lower()
    candidates = within if within is not None else [(_scope_of(p), p) for p in _files()]
    if scope:
        candidates = [(name, path) for name, path in candidates if name == scope]
    found = [(name, path) for name, path in candidates
             if any(lesson_id(t) == lesson for _, _, t in lessons(path))]
    if not found:
        raise ValueError(f"no lesson has ID {lesson} here; run memory-show --all to list lesson IDs")
    if len(found) > 1:
        raise ValueError(f"lesson {lesson} is saved in more than one place: "
                         + ", ".join(f"{name} ({path})" for name, path in found)
                         + "; pass --scope to pick one")
    path = found[0][1]
    with state.locked(path):
        items = lessons(path)
        matches = [item for item in items if lesson_id(item[2]) == lesson]
        if not matches:
            raise ValueError(f"lesson {lesson} changed while editing; list the lessons again")
        if len(matches) > 1:
            raise ValueError(f"more than one lesson in {path} has ID {lesson}; edit that file's lessons by hand")
        old = matches[0]
        items.remove(old)
        if text is not None:
            items = [item for item in items if item[2].lower() != text.lower()]
            items = _rank(items + [("human", state.now()[:10], text)])
        state.atomic_write(path, _render(_title(path), items))
    _rebuild_index()
    result = {"file": str(path), "scope": found[0][0], "old": f"[{old[0]}] {old[2]}"}
    if text is None:
        result["removed"] = True
    else:
        result.update(new=f"[human] {text}", lesson=lesson_id(text))
    return result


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
        for path in _files():
            items = lessons(path)
            if not items:
                continue
            humans = sum(1 for s, _, _ in items if s == "human")
            parts.append(f"\n## {path.relative_to(root()).as_posix()} ({len(items)} lessons, {humans} from you)\n")
        state.atomic_write(index, "".join(parts))


def show(repo: str | None, record: dict | None = None, *, everything: bool = False) -> str:
    """Show the index and top lessons across applicable scopes, human first.

    With `everything`, list every lesson with the ID memory-edit takes (the router's view); agents
    applying lessons get them without IDs, so the IDs can't leak into their work.
    """
    index = root() / "index.md"
    out = [index.read_text(encoding="utf-8") if index.exists() else "# stakes memory\n\n(no lessons yet)\n"]
    titles = {"task": "This task", "profile": "This professional", "project": "This repository",
              "general": "All work"}
    top = [(name, titles[name], path, lessons(path)[:None if everything else INDEX_TOP])
           for name, path in scopes(repo, record)]
    if everything:
        out.append("\nLesson IDs are for memory-edit; they aren't part of the lesson.\n")
    for source in SOURCES:
        for name, title, path, items in top:
            texts = [text for kind, _, text in items if kind == source]
            if texts:
                out.append(f"\n## {source.title()} lessons: {title}  (scope {name}; full list: {path})\n")
                out.extend(f"- [{source}] {text}" + (f"  (lesson {lesson_id(text)})" if everything else "") + "\n"
                           for text in texts)
    return "".join(out)
