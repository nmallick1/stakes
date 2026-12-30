"""stakes command line, called by the /stakes skill. End users never run it directly.

Every command prints JSON (or text for list/show/memory-show) and exits 1 with a message on failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import brief  # noqa: E402
import memory  # noqa: E402
import profiles  # noqa: E402
import rubric  # noqa: E402
import runs  # noqa: E402
import scoring  # noqa: E402
import state  # noqa: E402

MIN_PYTHON = (3, 10)


def _out(data) -> None:
    print(data if isinstance(data, str) else json.dumps(data, indent=2, sort_keys=True))


def _paths(record: dict) -> dict:
    folder = state.run_dir(record["id"])
    return {"run_dir": str(folder), "raw": str(folder / "raw.md"), "brief": str(folder / "brief.md"),
            "plan": str(folder / "private" / "plan.md"), "journal": str(folder / "private" / "journal.md"),
            "question": str(folder / "private" / "question.md"),
            "waiver": str(folder / "private" / "waiver.md"),
            "checks": str(folder / "checks"),
            "rubric": str(folder / "rubric.json"), "handoff": str(folder / "handoff"),
            "worktree": record["worktree"]}


def _show(record: dict) -> dict:
    return {"run": record, "paths": _paths(record), "next": runs.next_step(record)}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stakes_run")
    p.add_argument("--session", help="session id; defaults to the tool's session environment variable")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("start", help="start a run; its worktree is created after plan approval")
    c.add_argument("--task-file", required=True, help="file holding the user's raw request")
    c.add_argument("--description", required=True)
    c.add_argument("--work-type", required=True, choices=runs.WORK_TYPES)
    c.add_argument("--profile", required=True, help="one accountable professional, including relevant specialty")
    c.add_argument("--cwd", default=".")
    c = sub.add_parser("check-brief-file")
    c.add_argument("--file", required=True)

    c = sub.add_parser("list")
    c.add_argument("--all", action="store_true")
    c.add_argument("--cwd", default=".")

    for name in ("show", "resume", "check-brief", "check-plan", "approve-rubric", "present-plan", "confirm-plan", "present-question", "resolve-question", "dismiss-pending", "preflight-checks", "lock-rubric", "save-rubric",
                 "run-checks", "score"):
        sub.add_parser(name).add_argument("--run", required=True)
    c = sub.add_parser("present-rubric", help="show the rubric for approval")
    c.add_argument("--run", required=True)
    c.add_argument("--with-plan", action="store_true",
                   help="also present the plan written for a revised rubric, so one reply approves both")
    c = sub.add_parser("attempt-done", help="snapshot the next attempt once the doer's record is written last")
    c.add_argument("--run", required=True)
    c.add_argument("--verification", required=True,
                   help="the doer's record: where it used the result, the steps and what happened, or, when "
                        "end-to-end verification is waived, what it did and which checks it ran")
    c = sub.add_parser("present-waiver", help="show the user's request to skip end-to-end verification for confirmation")
    c.add_argument("--run", required=True)
    c.add_argument("--user-words", required=True, help="the user's own words asking to skip it")
    sub.add_parser("waive-verification", help="record the presented waiver after the user confirms it").add_argument(
        "--run", required=True)
    sub.add_parser("delete", help="delete a paused or completed run").add_argument("--run", required=True)
    c = sub.add_parser("profile-show")
    c.add_argument("--name", required=True)
    c = sub.add_parser("profile-save")
    c.add_argument("--name", required=True)
    c.add_argument("--file", required=True)
    c = sub.add_parser("attach-reviews")
    c.add_argument("--run", required=True)
    c.add_argument("--file", required=True)
    c = sub.add_parser("pause")
    c.add_argument("--run", required=True)
    c.add_argument("--reason", required=True)
    c = sub.add_parser("restart")
    c.add_argument("--run", required=True)
    c = sub.add_parser("saved-rubric", help="path of the approved general rubric for a work type")
    c.add_argument("--work-type", required=True, choices=runs.WORK_TYPES)
    c.add_argument("--profile", required=True, help="professional profile")

    c = sub.add_parser("memory-show")
    c.add_argument("--cwd", default=".")
    c.add_argument("--run")
    c.add_argument("--all", action="store_true", help="every lesson, not just the top ones per scope")
    c = sub.add_parser("memory-edit", help="change or remove one lesson in place, by the ID memory-show --all prints")
    c.add_argument("--id", required=True)
    c.add_argument("--run", help="look only in this run's memory (task, profile, project, general)")
    c.add_argument("--scope", choices=("task", "profile", "project", "general"),
                   help="which copy to change when the lesson is saved in more than one place")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--lesson", help="the lesson's new words; it becomes human feedback")
    g.add_argument("--remove", action="store_true")
    c = sub.add_parser("memory-add")
    c.add_argument("--lesson", required=True)
    c.add_argument("--source", required=True, choices=memory.SOURCES)
    c.add_argument("--scope", required=True, choices=("project", "general", "profile", "task"))
    c.add_argument("--run", help="file a project lesson under this run's repository, wherever you are")
    c.add_argument("--cwd", default=".")

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if sys.version_info < MIN_PYTHON:
        print(f"stakes needs Python {'.'.join(map(str, MIN_PYTHON))}+", file=sys.stderr)
        return 1
    session = state.current_session(args.session)
    try:
        _out(_dispatch(args, session))
        return 0
    except (runs.StakesError, ValueError, KeyError, OSError, TimeoutError) as exc:
        print(f"stakes: {exc.args[0] if isinstance(exc, KeyError) and exc.args else exc}", file=sys.stderr)
        return 1


def _dispatch(args, session: str | None):
    cmd = args.cmd
    if cmd == "start":
        task = Path(args.task_file).read_text(encoding="utf-8")
        return _show(runs.start(task, args.description, args.work_type, args.cwd, session, args.profile))
    if cmd == "list":
        return runs.format_runs(runs.list_runs(args.cwd, args.all), args.all)
    if cmd == "show":
        return _show(runs.touch(args.run, session))
    if cmd == "resume":
        return _show(runs.resume(args.run, session))
    if cmd == "restart":
        return _show(runs.restart(args.run, session))
    if cmd == "delete":
        return runs.delete_run(args.run)
    if cmd == "profile-show":
        path = profiles.path_for(args.name)
        shipped = None if path.exists() else profiles.builtin_path(args.name)
        return {"path": str(path), "exists": path.exists(), "builtin": str(shipped) if shipped else None}
    if cmd == "profile-save":
        return {"saved": str(profiles.save(args.name, Path(args.file).read_text(encoding="utf-8")))}
    if cmd == "check-brief-file":
        errors = brief.check(Path(args.file).read_text(encoding="utf-8"))
        if errors:
            raise ValueError("brief fails its checks:\n- " + "\n- ".join(errors))
        return {"ok": True}
    if cmd == "pause":
        return _show(runs.pause(args.run, args.reason, session))
    if cmd == "check-brief":
        errors = brief.check(brief.brief_path(args.run).read_text(encoding="utf-8"))
        if errors:
            raise ValueError("brief fails its checks:\n- " + "\n- ".join(errors))
        return {"ok": True}
    if cmd == "check-plan":
        errors = brief.plan_errors(brief.plan_path(args.run).read_text(encoding="utf-8"))
        if errors:
            raise ValueError("plan fails its checks:\n- " + "\n- ".join(errors))
        return {"ok": True}
    if cmd == "present-rubric":
        record = rubric.present(args.run, session, args.with_plan)
        shown = {**_show(record), "approval_needed": record["approval_needed"],
                 **rubric.metric_share_note(rubric.load(args.run)["criteria"])}
        return {**shown, "commands_note": brief.COMMAND_SCOPE_NOTE} if args.with_plan else shown
    if cmd == "approve-rubric":
        return _show(rubric.approve(args.run, session))
    if cmd == "present-plan":
        return {**_show(brief.present_plan(args.run, session)), "commands_note": brief.COMMAND_SCOPE_NOTE}
    if cmd == "confirm-plan":
        return _show(brief.confirm_plan(args.run, session))
    if cmd == "present-question":
        return _show(runs.present_question(args.run, session))
    if cmd == "resolve-question":
        return _show(runs.resolve_question(args.run, session))
    if cmd == "dismiss-pending":
        return _show(runs.dismiss_pending(args.run, session))
    if cmd == "preflight-checks":
        return {**scoring.preflight_checks(args.run, session),
                **rubric.metric_share_note(rubric.load(args.run)["criteria"])}
    if cmd == "lock-rubric":
        return _show(rubric.lock(args.run, session))
    if cmd == "save-rubric":
        return {"saved": str(rubric.save_general(args.run))}
    if cmd == "saved-rubric":
        path = rubric.saved_path(args.work_type, args.profile)
        shipped = None if path.exists() else rubric.builtin(args.work_type, args.profile)
        if shipped:
            shipped.update(rubric.metric_share_note(shipped["criteria"]))
        return {"path": str(path), "exists": path.exists(), "builtin": shipped}
    if cmd == "attempt-done":
        path = Path(args.verification)
        return scoring.attempt_done(args.run, session, path.read_text(encoding="utf-8"), path.stat().st_mtime)
    if cmd == "present-waiver":
        return _show(scoring.present_waiver(args.run, args.user_words, session))
    if cmd == "waive-verification":
        return _show(scoring.waive_verification(args.run, session))
    if cmd == "run-checks":
        return scoring.run_checks(args.run, session)
    if cmd == "attach-reviews":
        return scoring.attach_reviews(args.run, json.loads(Path(args.file).read_text(encoding="utf-8")), session)
    if cmd == "score":
        return scoring.score(args.run, session)
    if cmd == "memory-show":
        record = state.get_run(args.run) if args.run else None
        return memory.show(record["repo"] if record else _repo(args.cwd), record, everything=args.all)
    if cmd == "memory-edit":
        within = None
        if args.run:
            record = state.get_run(args.run)
            within = memory.scopes(record["repo"], record)
        return memory.edit(args.id, text=args.lesson, remove=args.remove, within=within, scope=args.scope)
    if cmd == "memory-add":
        repo = None
        path = None
        if args.scope in ("profile", "task"):
            if not args.run:
                raise ValueError(f"{args.scope} lessons require --run")
            path = memory.context_file(args.scope, state.get_run(args.run))
        if args.scope == "project":
            repo = state.get_run(args.run)["repo"] if args.run else _repo(args.cwd)
            if repo is None:
                raise ValueError("project lessons need a Git repository or --run; use --scope general")
        return {"saved": str(memory.add(args.lesson, args.source, repo, path=path))}
    raise ValueError(f"unknown command {cmd}")


def _repo(cwd: str) -> str | None:
    try:
        return runs.repo_key(runs.repo_root(cwd))
    except runs.StakesError:
        return None


if __name__ == "__main__":
    sys.exit(main())
