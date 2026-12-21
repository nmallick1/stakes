"""Reusable private professional profiles, and the profiles Stakes ships."""
from __future__ import annotations

from pathlib import Path

import state

BUILTIN_DIR = state.SKILL_DIR / "profiles"


def path_for(name: str) -> Path:
    _, slug, key = state.profile_key(name)
    return state.home() / "profiles" / f"{slug}-{key}.md"


def builtin_path(name: str) -> Path | None:
    """The profile shipped with Stakes under this name, if any; its first line is `# <name>`."""
    normalized, slug, _ = state.profile_key(name)
    path = BUILTIN_DIR / f"{slug}.md"
    if not path.is_file():
        return None
    heading = path.read_text(encoding="utf-8").splitlines()[0].removeprefix("#").strip()
    return path if state.profile_key(heading)[0] == normalized else None


def save(name: str, text: str) -> Path:
    if not text.strip():
        raise ValueError("profile cannot be empty")
    path = path_for(name)
    with state.locked(path):
        if path.exists():
            raise ValueError("profile already exists; reuse it rather than overwriting it")
        state.atomic_write(path, text.strip() + "\n")
    return path