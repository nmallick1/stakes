"""Run the PiP agent on your own task and Python project, every role on the GitHub Copilot SDK.

    python -m stakes.solve --project C:\\code\\mylib --task "Add ..." --doer claude-sonnet-5 \\
        --judge gpt-6-sol --out C:\\pip\\mylib

The project is never modified: the doer works in copies under --out and its change is written to
final.patch for you to review and apply. All code the doer wrote (its tests included) runs in a
throwaway container with no network, for the doer and the evaluator alike. Lessons accumulate in
--out\\memory, so later tasks in the same --out start from them; facts about the project itself are
kept per --project-key.

--arm pip-plan (the default) is the principal engineer's workflow (planning.py): plan, have the plan
reviewed, then deliver the work PR by PR, each reviewed; its plan and work journal are kept in
--out\\run-N\\plan. --arm pip codes straight away.

Writes, in --out: trajectories.jsonl (one row per attempt: diff, ratings, findings, reward; the last
row also carries the run's usage by role), final.patch, and run.json (which models played which role).

Needs: Docker running; `pip install microsoft-copilot-sdk bandit`; a Copilot login.
"""
import argparse
import json
import logging
import shlex
import time
from pathlib import Path
from typing import Optional, Sequence

from .checks import ContainerSandbox, code_diff
from .domain import SCALE_MAX
from .power import stay_awake
from .rubrics import code_review_rubric
from .trajectory import attempt_rows, metered, verdict_line

_TOOL = ("Run a bash command in a throwaway {image} container: your workspace is mounted read-only at /work "
         "(the working directory), only /tmp is writable, and there is no network. Each call starts fresh. "
         "Use it to reproduce behavior and run the tests, e.g. `{tests}`.")


def solve(args: argparse.Namespace) -> list[dict]:
    from .copilot_sdk import CopilotDoer, CopilotRuntime, copilot_agent, copilot_model, sandbox_tool
    project, out = Path(args.project).resolve(), Path(args.out).resolve()
    if not project.is_dir():
        raise SystemExit(f"no such project directory: {project}")
    if out.is_relative_to(project):
        raise SystemExit("--out must be outside the project: the doer's copies would end up inside it")
    task = Path(args.task_file).read_text(encoding="utf-8") if args.task_file else args.task
    out.mkdir(parents=True, exist_ok=True)
    reviewer = args.reviewer or args.doer
    (out / "run.json").write_text(json.dumps({"project": str(project), "arm": args.arm, "doer": args.doer, "reviewer": reviewer,
                                              "judge": args.judge, "iterations": args.iterations}, indent=2),
                                  encoding="utf-8")
    sandbox, tests = ContainerSandbox(args.image, args.docker), shlex.split(args.test_command)
    tool = _TOOL.format(image=args.image, tests=args.test_command)
    with stay_awake(), CopilotRuntime() as runtime:
        rubric = code_review_rubric(project, copilot_model(runtime, args.judge), sandbox=sandbox, test_command=tests)
        run = out / f"run-{len(list(out.glob('run-*'))) + 1}"
        doer = CopilotDoer(runtime, args.doer, baseline=project, workspaces=run,
                           tools_for=lambda workspace: (sandbox_tool(sandbox, workspace, tool),))
        agent = copilot_agent(runtime, args.arm, doer, rubric, reviewer, evidence=lambda a: code_diff(project, a),
                              work_dir=run / "plan", iterations=args.iterations, memory_dir=out / "memory",
                              project=args.project_key or project.name)
        runtime.drain_usage()
        started = time.monotonic()
        outcome = agent.run(task)
        rows = attempt_rows(outcome, lambda artifact: code_diff(project, artifact))
        rows[-1]["usage"] = metered(runtime, started)
    with (out / "trajectories.jsonl").open("a", encoding="utf-8") as trajectories:
        trajectories.writelines(json.dumps({"task": task, **row}) + "\n" for row in rows)
    (out / "final.patch").write_text(rows[-1]["patch"], encoding="utf-8")
    for row in rows:
        print(f"attempt {row['attempt']}: reward {row['reward']:+.2f}, overall {row['overall']:.0%}"
              f"{', ' + row['gate'] if row['gate'] else ''}")
        for criterion in rubric.criteria:
            print(f"    {criterion.id}: {row['ratings'][criterion.id]}/{SCALE_MAX} "
                  f"({'higher' if criterion.higher_is_better else 'lower'} is better)")
    print(verdict_line(rows[-1]))
    print(f"final change: {out / 'final.patch'}")
    return rows


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m stakes.solve", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True, help="the Python project to change (left untouched)")
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--task", help="what to do")
    task.add_argument("--task-file", help="a file holding what to do")
    parser.add_argument("--doer", required=True, help="Copilot model for the doer, e.g. claude-sonnet-5")
    parser.add_argument("--reviewer", help="Copilot model for the team (default: the doer's)")
    parser.add_argument("--judge", required=True, help="Copilot model for the judge; must be another vendor")
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--arm", choices=("pip-plan", "pip"), default="pip-plan",
                        help="pip-plan: plan, review the plan, then deliver PR by PR; pip: code straight away")
    parser.add_argument("--project-key", help="whose project lessons to use and keep (default: the project's "
                                              "folder name)")
    parser.add_argument("--test-command", default="python -m unittest discover -v",
                        help="runs the project's tests with per-test output (unittest -v or pytest -v)")
    parser.add_argument("--image", default="python:3.12-slim", help="container image the tests run in")
    parser.add_argument("--docker", default="docker")
    parser.add_argument("--out", required=True, help="output directory, outside the project")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="    %(levelname)s %(name)s: %(message)s")
    solve(args)


if __name__ == "__main__":
    main()
