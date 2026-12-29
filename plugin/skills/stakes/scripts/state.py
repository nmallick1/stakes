"""Durable stakes state: home folder layout, locked atomic JSON/text I/O, and the run registry.

Everything a run needs to survive context compaction or a new session lives here, on disk.
STAKES_HOME overrides the default ~/.stakes (used by tests).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

if os.name == "nt":
    import msvcrt
else:
    import fcntl

ACTIVE = ("in_progress", "paused")
WAITING_RUBRIC = "waiting for rubric approval"
WAITING_PLAN = "waiting for plan approval"
WAITING_QUESTION = "waiting for user response"
WAITING_WAIVER = "waiting for the user to confirm skipping end-to-end verification"
WAITING_APPROVAL = {"rubric": WAITING_RUBRIC, "plan": WAITING_PLAN,
                    "question": WAITING_QUESTION, "waiver": WAITING_WAIVER}
LOCK_TIMEOUT_S = 30.0
SESSION_ENV = ("COPILOT_AGENT_SESSION_ID", "CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")


def home() -> Path:
    return Path(os.environ.get("STAKES_HOME") or Path.home() / ".stakes").resolve()


SKILL_DIR = Path(__file__).resolve().parent.parent


def profile_key(name: str) -> tuple[str, str, str]:
    """A professional profile's normalized name, file-name slug and short hash.

    Saved profiles and rubrics are keyed by slug and hash so distinct names never collide; shipped
    ones by slug alone, and they record their name so a lookup can confirm the match.
    """
    normalized = " ".join(name.casefold().split())
    if not normalized:
        raise ValueError("profile is required")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")[:60] or "profile"
    return normalized, slug, hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def run_dir(run_id: str) -> Path:
    return home() / "runs" / run_id


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write_json(path: Path, data: Any) -> None:
    atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def _try_lock(fh) -> bool:
    try:
        if os.name == "nt":
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fh) -> None:
    if os.name == "nt":
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def locked(path: Path, timeout: float = LOCK_TIMEOUT_S, busy: str | None = None) -> Iterator[None]:
    """Cross-process exclusive lock on a file beside `path`.

    The OS holds the lock (msvcrt/fcntl) and releases it if the process dies, so there is no stale
    lock to reclaim. The lock file itself is left in place; deleting it would race with waiters.
    """
    lock = path.with_name(path.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with open(lock, "a+b") as fh:
        while not _try_lock(fh):
            if time.monotonic() > deadline:
                raise TimeoutError(busy or f"could not lock {path} within {timeout:.0f}s")
            time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(fh)


@contextmanager
def run_operation(run_id: str) -> Iterator[None]:
    """Serialise operations on a run, including deletion of its directory.

    Keep the lock outside the run directory so deletion can safely remove that directory on Windows.
    """
    if not re.fullmatch(r"[0-9a-f]{6}", run_id):
        raise ValueError("run id must be six lowercase hexadecimal characters")
    with locked(home() / "locks" / "runs" / run_id, timeout=5,
                busy=f"another stakes command is working on run {run_id}; wait for it to finish"):
        yield


def registry_path() -> Path:
    return home() / "registry.json"


def load_registry() -> dict[str, dict]:
    return read_json(registry_path(), {"runs": {}})["runs"]


def add_run(record: dict) -> None:
    path = registry_path()
    with locked(path):
        data = read_json(path, {"runs": {}})
        if record["id"] in data["runs"]:
            raise ValueError(f"run id already exists: {record['id']}")
        data["runs"][record["id"]] = record
        write_json(path, data)


def get_run(run_id: str) -> dict:
    record = load_registry().get(run_id)
    if record is None:
        raise KeyError(f"unknown run id: {run_id}")
    return record


def update_run(run_id: str, change: Callable[[dict], None]) -> dict:
    """Apply `change` to one run record under the registry lock and return the saved record."""
    path = registry_path()
    with locked(path):
        data = read_json(path, {"runs": {}})
        record = data["runs"].get(run_id)
        if record is None:
            raise KeyError(f"unknown run id: {run_id}")
        change(record)
        record["updated"] = now()
        write_json(path, data)
        return record


def remove_run(run_id: str) -> None:
    """Remove a run from the registry under the same lock used to create runs."""
    path = registry_path()
    with locked(path):
        data = read_json(path, {"runs": {}})
        if run_id not in data["runs"]:
            raise KeyError(f"unknown run id: {run_id}")
        del data["runs"][run_id]
        write_json(path, data)


def current_session(explicit: str | None = None) -> str | None:
    """The calling tool's session id; unexpanded placeholders such as '${X}' are ignored."""
    for value in [explicit] + [os.environ.get(name) for name in SESSION_ENV]:
        if value and value.strip() and "${" not in value:
            return value.strip()
    return None


def remember_session(record: dict, session: str | None) -> None:
    """Keep every session id that worked on the run, most recent first."""
    if session:
        record["sessions"] = [session] + [s for s in record.get("sessions", []) if s != session]


def verification_required(record: dict) -> bool:
    """Whether the approved plan requires independent end-to-end verification the user has not waived."""
    plan = record.get("verification")
    return bool(plan and not plan.get("waived_by_user"))


def pending_approval(record: dict) -> str | None:
    stage = record.get("pending_approval")
    return stage if stage in WAITING_APPROVAL else None


def require_presentable(record: dict, stage: str) -> None:
    pending = pending_approval(record)
    if pending and pending != stage:
        raise ValueError(f"the {pending} is awaiting a response")
    if record["status"] != "in_progress" and not (
            record["status"] == "paused" and record.get("reason") == WAITING_APPROVAL[stage]):
        raise ValueError("resume the run before presenting this approval")


def require_plan_open(record: dict) -> None:
    """The rubric and plan can change only until the user approves the plan; then both are fixed."""
    if record.get("plan_hash") or record.get("attempt") or record.get("pending"):
        raise ValueError("the plan is approved, so the rubric and plan are fixed; a change needs another "
                         "cycle: pause this run, then /stakes restart <id>")


def wait_for_approval(record: dict, stage: str, fingerprint: str) -> None:
    record[f"{stage}_presented_hash"] = fingerprint
    record["pending_approval"] = stage
    record["status"], record["reason"] = "paused", WAITING_APPROVAL[stage]


def finish_approval(record: dict, stage: str, fingerprint: str) -> None:
    """Record the user's reply to the presented `stage`: it must be the pending one, shown unchanged."""
    pending = pending_approval(record)
    if pending != stage:
        raise ValueError(f"the {pending} is awaiting a response" if pending
                         else f"present the {stage} and wait for the user's reply before recording it")
    if record.get(f"{stage}_presented_hash") != fingerprint:
        raise ValueError(f"the {stage} changed after it was presented; present the current {stage} again")
    if record["status"] != "in_progress" and not (
            record["status"] == "paused" and record.get("reason") == WAITING_APPROVAL[stage]):
        raise ValueError(f"resume the run before confirming its {stage}")
    record["pending_approval"] = None
    record["status"], record["reason"] = "in_progress", ""


def norm_path(path: str | Path) -> str:
    return os.path.normcase(os.path.realpath(path))
