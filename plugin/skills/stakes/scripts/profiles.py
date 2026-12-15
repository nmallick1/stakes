"""Reusable private professional profiles."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import state


def path_for(name: str) -> Path:
    normalized = " ".join(name.casefold().split())
    if not normalized:
        raise ValueError("profile name is required")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")[:60] or "profile"
    key = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return state.home() / "profiles" / f"{slug}-{key}.md"


def save(name: str, text: str) -> Path:
    if not text.strip():
        raise ValueError("profile cannot be empty")
    path = path_for(name)
    with state.locked(path):
        if path.exists():
            raise ValueError("profile already exists; reuse it rather than overwriting it")
        state.atomic_write(path, text.strip() + "\n")
    return path
