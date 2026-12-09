"""The work journal: one append-only Markdown file per task holding every decision, assumption, open
question and deviation, recorded the moment it is made. The doer reopens it whenever its context is
compacted, and its own team reads it to challenge the assumptions. The evaluator never sees it: it judges
the work, not the author's reasons for it.

    - J-3 [attempt 1, PR-2] assumption (replaces J-1): the cache is per process

An entry is never edited or deleted; one that turns out wrong is replaced by a later entry naming it.
"""
import re
import threading
from pathlib import Path
from typing import Union

from .domain import one_line

KINDS = ("decision", "assumption", "question", "deviation")
_ENTRY = re.compile(r"^- J-(\d+) ")


class Journal:
    def __init__(self, path: Union[str, Path], task: str) -> None:
        self.path = Path(path)
        self.stage = ""  # where the work is, e.g. "attempt 1, PR-2"; set by the agent
        self._lock = threading.Lock()
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(f"# Work journal\n\nTask: {one_line(task)}\n\nAppend-only: an entry that turns "
                                 "out wrong is replaced by a later one naming it, never edited.\n\n",
                                 encoding="utf-8")

    def add(self, kind: str, text: str, replaces: str = "") -> str:
        """Append one entry and return its id. `replaces`: the id of an earlier entry it corrects."""
        text, replaces = one_line(text), one_line(replaces)
        if kind not in KINDS or not text:
            raise ValueError(f"a journal entry needs a kind in {KINDS} and text")
        with self._lock:
            ids = self._ids()
            if replaces and replaces not in ids:
                raise ValueError(f"{replaces!r} is not an entry in the journal ({', '.join(ids) or 'none yet'})")
            entry = f"J-{len(ids) + 1}"
            with self.path.open("a", encoding="utf-8") as file:
                file.write(f"- {entry} [{self.stage or 'start'}] {kind}{f' (replaces {replaces})' if replaces else ''}"
                           f": {text}\n")
            return entry

    def text(self) -> str:
        return self.path.read_text(encoding="utf-8")

    def _ids(self) -> list[str]:
        return [f"J-{match[1]}" for line in self.text().splitlines() if (match := _ENTRY.match(line))]
