"""Run lifecycle: create a run with its own Git worktree, list, show, pause and resume."""
from __future__ import annotations

import re
import secrets
import subprocess
from pathlib import Path

import state

MAX_ATTEMPTS = 2
WORK_TYPES = ("code", "document")


class StakesError(Exception):
    """A user-facing failure: printed as-is, exit code 1."""


def git(*args: str, cwd: str | Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise StakesError(f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def repo_root(path: str | Path) -> Path:
    return Path(git("rev-parse", "--show-toplevel", cwd=path)).resolve()


def normalize_remote(url: str) -> str:
    """host/owner/repo, lowercased, without scheme, credentials, port or .git."""
    url = url.strip()
    scp = re.match(r"^[\w.-]+@([\w.-]+):(.+)$", url)
    if scp:
        host, path = scp.groups()
    else:
        url = re.sub(r"^[a-z+]+://", "", url, flags=re.I)
        url = url.split("@", 1)[-1]
        host, _, path = url.partition("/")
        host = host.split(":", 1)[0]
    path = re.sub(r"\.git$", "", path.strip("/"))
    return f"{host}/{path}".lower()


def repo_key(root: Path) -> str:
    try:
        return normalize_remote(git("remote", "get-url", "origin", cwd=root))
    except StakesError:
        return state.norm_path(root)


def _new_id(existing: dict) -> str:
    while True:
        run_id = secrets.token_hex(3)
        if run_id not in existing:
            return run_id


def new_run(task: str, description: str, work_type: str, cwd: str | Path, session: str | None,
            profile: str) -> dict:
    if work_type not in WORK_TYPES:
        raise StakesError(f"work type must be one of {', '.join(WORK_TYPES)}")
    if not task.strip():
        raise StakesError("the task is empty")
    profile = " ".join(profile.split())
    if not profile:
        raise StakesError("select one accountable professional profile")
    root = repo_root(cwd)
    base = git("rev-parse", "HEAD", cwd=root)
    run_id = _new_id(state.load_registry())
    worktree = state.home() / "worktrees" / f"{root.name}-{run_id}"
    branch = f"stakes/{run_id}"
    git("worktree", "add", "-b", branch, str(worktree), base, cwd=root)

    folder = state.run_dir(run_id)
    for sub in ("private", "packets", "verdicts", "handoff"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    state.atomic_write(folder / "raw.md", task.strip() + "\n")
    state.atomic_write(folder / "private" / "journal.md", f"# Decision journal for run {run_id}\n\n")

    record = {
        "id": run_id, "description": description.strip()[:120], "work_type": work_type,
        "workflow_version": 2, "profile": profile,
        "repo": repo_key(root), "repo_path": str(root), "worktree": str(worktree), "branch": branch,
        "base": base, "status": "in_progress", "reason": "", "attempt": 0, "max_attempts": MAX_ATTEMPTS,
        "pending": None, "best_attempt": None, "best_rank": None, "last_decision": None,
        "brief_hash": None, "plan_hash": None, "approved_rubric_hash": None,
        "rubric_hash": None, "gaps_accepted": [],
        "sessions": [session] if session else [], "created": state.now(), "updated": state.now(),
    }
    state.add_run(record)
    return record


def touch(run_id: str, session: str | None) -> dict:
    return state.update_run(run_id, lambda r: state.remember_session(r, session))


def list_runs(cwd: str | Path, everywhere: bool) -> list[dict]:
    runs = list(state.load_registry().values())
    runs.sort(key=lambda r: r["updated"], reverse=True)
    if everywhere:
        runs.sort(key=lambda r: r["repo"])  # stable: newest first within each repo
        return runs
    key = repo_key(repo_root(cwd))
    return [r for r in runs if r["repo"] == key]


def format_runs(runs: list[dict], everywhere: bool) -> str:
    if not runs:
        return "No stakes runs." if everywhere else "No stakes runs for this repository."
    lines, last_repo = [], None
    for r in runs:
        if everywhere and r["repo"] != last_repo:
            lines.append(f"\n{r['repo']}")
            last_repo = r["repo"]
        status = r["status"] + (f" ({r['reason']})" if r.get("reason") else "")
        lines.append(f"  {r['id']}  {status:<28} attempt {r['attempt']}/{r['max_attempts']}  "
                     f"{r['updated']}  {r['description']}")
        lines.append(f"          sessions: {', '.join(r.get('sessions') or ['(none recorded)'])}")
    return "\n".join(lines).lstrip("\n")


def pause(run_id: str, reason: str, session: str | None) -> dict:
    if not reason.strip():
        raise StakesError("a pause needs a reason")

    def change(r: dict) -> None:
        if r["status"] not in state.ACTIVE:
            raise StakesError(f"run {run_id} is {r['status']}; only active runs can pause")
        r["status"], r["reason"] = "paused", reason.strip()
        state.remember_session(r, session)
    return state.update_run(run_id, change)


def resume(run_id: str, session: str | None) -> dict:
    def change(r: dict) -> None:
        if r["status"] not in state.ACTIVE:
            raise StakesError(f"run {run_id} is {r['status']} and cannot resume")
        r["status"], r["reason"] = "in_progress", ""
        state.remember_session(r, session)
    return state.update_run(run_id, change)


def accept_gaps(run_id: str, gaps: list[str], session: str | None) -> dict:
    def change(r: dict) -> None:
        r["gaps_accepted"] = sorted(set(r.get("gaps_accepted", [])) | {g.strip() for g in gaps if g.strip()})
        state.remember_session(r, session)
    return state.update_run(run_id, change)


def next_step(record: dict) -> str:
    """What the skill should do next, derived only from on-disk state."""
    folder = state.run_dir(record["id"])
    if record["status"] not in state.ACTIVE:
        return f"run is {record['status']}; nothing to do"
    if record["status"] == "paused":
        return f"paused: {record['reason']}. Resolve it, then `resume`."
    if not record.get("brief_hash"):
        return "step 1: write brief.md, run check-brief, get the human's confirmation, then confirm-brief"
    if not (folder / "private" / "plan.md").exists():
        return "step 2: write private/plan.md and get the whole-plan review"
    if record.get("workflow_version") == 2:
        import brief
        try:
            brief.verify_plan(record)
        except (ValueError, FileNotFoundError):
            if record.get("pending") or record["attempt"]:
                return "approved plan changed after work started; restore it or start a new run"
            return "step 2: review the plan independently, present it to the user, then confirm-plan"
    if not record.get("rubric_hash"):
        if record.get("workflow_version") == 2:
            return "step 3: run preflight-checks, review its results, then lock-rubric"
        return "step 3: write rubric.json, then lock-rubric"
    if record.get("pending"):
        n = record["pending"]
        if not (folder / "packets" / f"attempt-{n}" / "checks.json").exists():
            return f"step 4: attempt {n} is snapshotted; run-checks (needs the human's OK to run project code)"
        if record.get("workflow_version") == 2:
            return f"step 5: record any required human assessments for attempt {n}, then score"
        return f"step 5: give packets/attempt-{n} to the evaluator, then score its verdict"
    return f"step 4: attempt {record['attempt'] + 1} of {record['max_attempts']}"
