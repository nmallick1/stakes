"""Run lifecycle: prepare runs, create approved Git worktrees, pause, resume and restart."""
from __future__ import annotations

import re
import secrets
import shutil
import subprocess
from pathlib import Path

import state

MAX_ATTEMPTS = 2
WORK_TYPES = ("code", "document")
APPROVE_COMMAND = {"rubric": "approve-rubric", "plan": "confirm-plan", "question": "resolve-question",
                   "waiver": "waive-verification"}


class StakesError(Exception):
    """A user-facing failure: printed as-is, exit code 1."""


def git(*args: str, cwd: str | Path, strip: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise StakesError(f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip() if strip else result.stdout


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
    lock_dir = state.home() / "locks" / "runs"
    while True:
        run_id = secrets.token_hex(3)
        if run_id not in existing and not (lock_dir / f"{run_id}.lock").exists():
            return run_id


def start(task: str, description: str, work_type: str, cwd: str | Path, session: str | None,
          profile: str, *, base_override: str | None = None, restarted_from: str | None = None) -> dict:
    """Create a run for one accountable professional; the worktree waits for plan approval."""
    if work_type not in WORK_TYPES:
        raise StakesError(f"work type must be one of {', '.join(WORK_TYPES)}")
    profile = " ".join(profile.split())
    if not profile:
        raise StakesError("select one accountable professional profile")
    if not task.strip():
        raise StakesError("the task is empty")
    root = repo_root(cwd)
    base = git("rev-parse", f"{base_override or 'HEAD'}^{{commit}}", cwd=root)
    run_id = _new_id(state.load_registry())
    worktree = state.home() / "worktrees" / f"{root.name}-{run_id}"
    branch = f"stakes/{run_id}"
    folder = state.run_dir(run_id)
    for sub in ("private", "packets", "verdicts", "handoff", "checks"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    state.atomic_write(folder / "raw.md", task.strip() + "\n")
    state.atomic_write(folder / "private" / "journal.md", f"# Decision journal for run {run_id}\n\n")

    record = {
        "id": run_id, "description": description.strip()[:120], "work_type": work_type,
        "profile": profile, "restarted_from": restarted_from, "pending_approval": None,
        "repo": repo_key(root), "repo_path": str(root), "worktree": str(worktree), "branch": branch,
        "base": base, "status": "in_progress", "reason": "", "attempt": 0, "max_attempts": MAX_ATTEMPTS,
        "pending": None, "best_attempt": None, "best_rank": None, "last_decision": None,
        "brief_hash": None, "plan_hash": None, "approved_rubric_hash": None, "rubric_approval_hash": None,
        "rubric_hash": None, "commands_approved": False,
        "sessions": [session] if session else [], "created": state.now(), "updated": state.now(),
    }
    state.add_run(record)
    return record


def ensure_worktree(record: dict) -> None:
    """Create the run worktree only after the plan and rubric have been approved."""
    path = Path(record["worktree"])
    if path.exists():
        if (git("rev-parse", "--abbrev-ref", "HEAD", cwd=path) != record["branch"]
                or git("rev-parse", "HEAD", cwd=path) != record["base"]
                or git("status", "--porcelain", cwd=path)):
            raise StakesError("existing run worktree differs from the original base")
        return
    git("worktree", "add", "-b", record["branch"], str(path), record["base"], cwd=record["repo_path"])


def restart(run_id: str, session: str | None) -> dict:
    """Start a new run at the original base, leaving the previous result intact.

    A paused run can restart once its plan is approved, because only a new run can change its rubric
    or plan; it is then superseded, so it no longer awaits anything.
    """
    with state.run_operation(run_id):
        previous = state.get_run(run_id)
        fixed = previous["status"] == "paused" and previous.get("plan_hash")
        if previous["status"] not in ("retained", "fired") and not fixed:
            raise StakesError("only a finished run, or a paused run whose plan is approved, can be restarted; "
                              "before plan approval, change the rubric or plan in the run itself")
        task = (state.run_dir(run_id) / "raw.md").read_text(encoding="utf-8")
        new = start(task, previous["description"], previous["work_type"], previous["repo_path"], session,
                    previous["profile"], base_override=previous["base"], restarted_from=run_id)
        if fixed:
            state.update_run(run_id, lambda r: r.update(status="superseded", reason=f"restarted as {new['id']}",
                                                        pending_approval=None))
        return new


def delete_run(run_id: str) -> dict:
    """Delete a paused or completed run without discarding committed Git work or learned memory."""
    if not re.fullmatch(r"[0-9a-f]{6}", run_id):
        raise StakesError("run id must be six lowercase hexadecimal characters")

    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if record["status"] == "in_progress":
            raise StakesError("an in-progress run cannot be deleted; pause or finish it first")
        if record["status"] not in ("paused", "retained", "fired", "superseded"):
            raise StakesError(f"run {run_id} has unexpected status {record['status']!r}")
        registry = state.load_registry()
        dependents = []
        for candidate_id, candidate in registry.items():
            if candidate_id == run_id:
                continue
            parent_id = candidate.get("restarted_from")
            visited = set()
            while parent_id and parent_id not in visited:
                if parent_id == run_id:
                    dependents.append(candidate_id)
                    break
                visited.add(parent_id)
                parent = registry.get(parent_id)
                parent_id = parent.get("restarted_from") if parent else None
        if dependents:
            raise StakesError("this run is referenced by restarted runs "
                              + ", ".join(sorted(dependents)) + "; delete those runs first")

        worktree = Path(record["worktree"])
        expected = state.home() / "worktrees" / f"{Path(record['repo_path']).name}-{run_id}"
        if worktree.resolve() != expected.resolve():
            raise StakesError("refusing to delete an unexpected worktree path")
        worktree_removed = False
        if worktree.is_symlink():
            raise StakesError("refusing to remove a worktree symlink")
        if worktree.exists():
            if not worktree.is_dir():
                raise StakesError("the run worktree path exists but is not a directory")
            root = repo_root(record["repo_path"])
            if Path(git("rev-parse", "--show-toplevel", cwd=worktree)).resolve() != worktree.resolve():
                raise StakesError("the recorded worktree path is not a Git worktree")
            if record["branch"] != f"stakes/{run_id}" or git(
                    "rev-parse", "--abbrev-ref", "HEAD", cwd=worktree) != record["branch"]:
                raise StakesError("the worktree is no longer on this run's expected branch")
            if git("status", "--porcelain", "--untracked-files=all", cwd=worktree):
                raise StakesError("the run worktree has uncommitted or untracked files; preserve or clean them first")
            git("worktree", "remove", str(worktree), cwd=root)
            worktree_removed = True

        folder = state.run_dir(run_id)
        if folder.is_symlink():
            raise StakesError("refusing to remove a run directory symlink")
        if folder.exists():
            if not folder.is_dir():
                raise StakesError("the run directory exists but is not a directory")
            shutil.rmtree(folder)
        state.remove_run(run_id)
        return {"deleted": run_id, "worktree_removed": worktree_removed,
                "branch_preserved": record["branch"], "attempt_tags_preserved": True,
                "memory_preserved": True}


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
    with state.run_operation(run_id):
        return state.update_run(run_id, change)


def question_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "private" / "question.md"


def present_question(run_id: str, session: str | None) -> dict:
    import brief
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "question")
        text = question_path(run_id).read_text(encoding="utf-8")
        if not text.strip():
            raise ValueError("write the question and its context before presenting it")
        def change(r: dict) -> None:
            state.wait_for_approval(r, "question", brief.digest(text))
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def resolve_question(run_id: str, session: str | None) -> dict:
    import brief
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if state.pending_approval(record) != "question":
            raise ValueError("no question is awaiting a response")
        value = brief.digest(question_path(run_id).read_text(encoding="utf-8"))
        def change(r: dict) -> None:
            state.finish_approval(r, "question", value)
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def dismiss_pending(run_id: str, session: str | None) -> dict:
    """Leave a pending interaction without approving it, so a different stage can be revised."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        stage = state.pending_approval(record)
        if not stage:
            raise ValueError("no response is pending")
        state.require_presentable(record, stage)
        def change(r: dict) -> None:
            r[f"{stage}_presented_hash"] = r["plan_shown_hash"] = None
            r["pending_approval"] = None
            r["status"], r["reason"] = "in_progress", ""
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def resume(run_id: str, session: str | None) -> dict:
    def change(r: dict) -> None:
        if r["status"] not in state.ACTIVE:
            raise StakesError(f"run {run_id} is {r['status']} and cannot resume")
        pending = state.pending_approval(r)
        if pending:
            r["status"], r["reason"] = "paused", state.WAITING_APPROVAL[pending]
        else:
            r["status"], r["reason"] = "in_progress", ""
        state.remember_session(r, session)
    with state.run_operation(run_id):
        return state.update_run(run_id, change)


def next_step(record: dict) -> str:
    """What the router should do next, derived only from on-disk state."""
    import brief
    import rubric
    import scoring
    if record["status"] not in state.ACTIVE:
        return f"run is {record['status']}; nothing to do"
    pending = state.pending_approval(record)
    if record["status"] == "paused" and (not pending or record.get("reason") != state.WAITING_APPROVAL[pending]):
        return f"paused: {record['reason']}. Resolve it, then `resume`."
    if pending:
        try:
            if pending == "question":
                current = brief.digest(question_path(record["id"]).read_text(encoding="utf-8"))
            elif pending == "waiver":
                current = brief.digest(scoring.waiver_path(record["id"]).read_text(encoding="utf-8"))
            elif pending == "rubric":
                text = brief.brief_path(record["id"]).read_text(encoding="utf-8")
                current = rubric.approval_fingerprint(rubric.load(record["id"]), brief.digest(text))
                if record.get("plan_shown_hash"):
                    if brief.presentable_plan_digest(record["id"]) != record["plan_shown_hash"]:
                        current = None
                    elif current == record.get("rubric_presented_hash"):
                        return ("waiting for the user's reply to the rubric and plan, shown together; relay "
                                "requested changes, or on approval run approve-rubric, then confirm-plan")
            else:
                current = brief.plan_presentation_fingerprint(record)
                if brief.digest(brief.brief_path(record["id"]).read_text(encoding="utf-8")) != record["brief_hash"]:
                    current = None
            if current == record.get(f"{pending}_presented_hash"):
                return (f"waiting for the user's reply to the {pending}; relay requested changes to the agent "
                        f"that wrote it, or record an approval with {APPROVE_COMMAND[pending]}")
        except (ValueError, FileNotFoundError, TypeError):
            pass
        return f"the presented {pending} or its inputs changed; present the updated {pending} again"
    if record.get("plan_hash") or record.get("pending") or record["attempt"]:
        try:
            brief.verify_plan(record)
        except (ValueError, FileNotFoundError):
            return ("the approved brief, rubric or plan changed after plan approval, when they are fixed; "
                    "restore it, or pause the run and start another cycle with /stakes restart")
    try:
        current = rubric.approval_fingerprint(rubric.load(record["id"]), record["brief_hash"] or "")
    except (ValueError, FileNotFoundError):
        current = None
    if not record.get("brief_hash") or not current or record.get("rubric_approval_hash") != current:
        return ("step 1: have the rubric author write brief.md and rubric.json, check-brief, then present-rubric "
                "(it records the approval itself when the general criteria were approved before)")
    plan = brief.plan_path(record["id"])
    if not plan.exists() or (not record.get("pending") and not record["attempt"]
                             and brief.plan_errors(plan.read_text(encoding="utf-8"))):
        return "step 2: have the doer finish private/plan.md and its independent plan review before presenting it"
    try:
        brief.verify_plan(record)
    except (ValueError, FileNotFoundError):
        return "step 2: present-plan, relay the user's reply, then confirm-plan"
    if not record.get("rubric_hash"):
        return "step 3: run preflight-checks, fix any broken check command, then lock-rubric"
    if record.get("pending"):
        n = record["pending"]
        packet = scoring.packet_dir(record["id"], n)
        if not (packet / "checks.json").exists():
            return f"step 4: attempt {n} is snapshotted; run-checks"
        if scoring.slept_checks(record["id"], n):
            return f"step 4: the machine slept through checks of attempt {n}; run-checks again"
        if record["work_type"] == "code" and not (packet / "peer-reviews.json").exists():
            return f"step 5: obtain independent specialist reports for attempt {n}, then attach-reviews"
        if not (packet / scoring.VERDICT).exists():
            if state.verification_required(record):
                return (f"step 5: ask the independent evaluator to review packets/attempt-{n} and use the result "
                        "end to end through its own subagents, then score; retry fixable blockers within "
                        "the approved plan")
            return f"step 5: ask the independent evaluator to review packets/attempt-{n}, then score"
        if state.verification_required(record):
            try:
                outcome = scoring.reported_verification_outcome(record)
            except ValueError:
                return f"step 5: have the independent evaluator repair the invalid verdict for attempt {n}"
            if outcome == "blocked":
                return (f"step 5: independent verification is blocked for attempt {n}; retry within the approved "
                        "plan, or pause if new access or a decision outside that plan is needed")
        return f"step 5: score the independent evaluator's findings for attempt {n}"
    if state.verification_required(record):
        return (f"step 4: attempt {record['attempt'] + 1} of {record['max_attempts']}: the doer implements, uses the "
                "result end to end, writes its record last, then attempt-done --verification "
                "<run folder>/private/verification.md")
    return (f"step 4: attempt {record['attempt'] + 1} of {record['max_attempts']}: the doer implements and writes its "
            "record last, then attempt-done --verification <run folder>/private/verification.md")
