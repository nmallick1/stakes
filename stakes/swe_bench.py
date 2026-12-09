"""SWE-bench Verified benchmark for the PiP agent, with every role on the GitHub Copilot SDK.

    python -m stakes.swe_bench run --doer claude-sonnet-5 --judge gpt-6-sol --out C:\\swe\\pilot
    python -m stakes.swe_bench score --out C:\\swe\\pilot     # official grading, then metrics
    python -m stakes.swe_bench metrics --out C:\\swe\\pilot   # any time, even mid-run

`run` solves each sampled instance with PipAgent and records, per attempt, the patch, the evaluator's
scorecard and the reward (trajectories.jsonl, also usable as preference data). It writes predictions for
every attempt, so `score` (the official harness, run in its own process) shows whether the evaluator's
pressure turned into more resolved issues, and whether "retained" predicts "resolved".
`run --arm plain` is the control: the same doer given only the issue, one attempt, no team (PlainAgent),
scored by the same evaluator. Run both arms on the same sample (same --sample and --seed) into separate
--out directories and compare their metrics.

The doer never sees the hidden tests. In the loop, the evaluator runs only the test files the doer's
change touched, inside the instance's official SWE-bench image (no network). The official harness
grades the final patches against the hidden FAIL_TO_PASS / PASS_TO_PASS tests.

Needs: Docker running; `pip install swebench microsoft-copilot-sdk bandit`; a Copilot login.
"""
import argparse
import hashlib
import json
import logging
import os
import random
import re
import shlex
import statistics
import time
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Optional, Sequence

from .agent import PlainAgent
from .checks import ContainerSandbox, TestRunner, code_diff, is_test_file
from .checks.sandbox import Completed
from .domain import Outcome
from .evaluation import EvalEngine
from .power import stay_awake
from .rubrics import code_review_rubric
from .trajectory import add_usage, attempt_rows, final_usage, metered, verdict_line

DATASET = "SWE-bench/SWE-bench_Verified"
_START_TESTS = ": '>>>>> Start Test Output'"
_SETUP_SKIPPED = ("git status", "git show", "git -c core.fileMode=false diff", "python -m pip install",
                  "python setup.py install")
_PATCH_FAILED = "pip-eval: the change did not apply"
_INSTALL_FAILED = "pip-eval: the project did not reinstall"
_PROJECT_INSTALL = re.compile(r"^(python -m pip install (.* )?(-e )?\.(\[[\w,-]+\])?( .*)?|python setup\.py install)$")
# A change to these needs the project rebuilt (compiled extensions, build configuration) to take effect.
_BUILD_INPUTS = (".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".pyx", ".pxd", ".pxi", ".f", ".f90")
_BUILD_FILES = ("setup.py", "setup.cfg", "pyproject.toml", "meson.build")


def load_instances(sample: Optional[int] = None, seed: int = 0, ids: Sequence[str] = ()) -> list[dict]:
    from swebench.harness.utils import load_swebench_dataset
    instances = load_swebench_dataset(DATASET, "test")
    if ids:
        wanted = set(ids)
        instances = [i for i in instances if i["instance_id"] in wanted]
        if len(instances) != len(wanted):
            raise ValueError(f"unknown instance ids: {sorted(wanted - {i['instance_id'] for i in instances})}")
    random.Random(seed).shuffle(instances)
    return instances[:sample] if sample else instances


# --- git: the doer's workspace is a checkout of base_commit with no later history ---------------------

def git(repo: Path, *args: str, env: Optional[dict] = None, timeout_s: float = 1800, bare: bool = False) -> str:
    """`bare`: repo is a git directory, named explicitly (some configs forbid discovering a bare one). Output
    is decoded losslessly, line endings untouched (text mode would rewrite them and corrupt patches)."""
    process = subprocess.run(["git", "--git-dir" if bare else "-C", str(repo), *args], capture_output=True,
                             env=env, timeout=timeout_s)
    if process.returncode != 0:
        error = process.stderr.decode("utf-8", "replace").strip()[-400:]
        raise RuntimeError(f"git {' '.join(args[:3])} failed in {repo}: {error}")
    return process.stdout.decode("utf-8", "surrogateescape")


def checkout(instance: dict, mirrors: Path, dest: Path) -> None:
    """dest: the repository at base_commit. Its objects come from a shared mirror, but it has no refs,
    tags or remotes, so nothing in it leads to the upstream fix. Its `.git` is the evaluator's trusted
    git metadata: the doer works in copies without it (see CopilotDoer), and every diff uses this one."""
    mirror = mirrors / (instance["repo"].replace("/", "__") + ".git")
    if not mirror.exists():
        mirrors.mkdir(parents=True, exist_ok=True)
        git(mirrors, "clone", "--mirror", "--quiet", f"https://github.com/{instance['repo']}.git", mirror.name)
    base = instance["base_commit"]
    if subprocess.run(["git", "--git-dir", str(mirror), "cat-file", "-e", f"{base}^{{commit}}"],
                      capture_output=True).returncode != 0:
        git(mirror, "fetch", "--quiet", "origin", bare=True)
    git(dest.parent, "init", "--quiet", dest.name)
    git(dest, "config", "core.autocrlf", "false")  # byte-identical to the Linux checkout the tests run on
    git(dest, "config", "core.longpaths", "true")
    (dest / ".git" / "objects" / "info" / "alternates").write_text(str((mirror / "objects").resolve()) + "\n", newline="\n")
    git(dest, "checkout", "--quiet", "--detach", base)


def tree_diff(tree: Path, repo: Path, base: str, *options: str) -> str:
    """`git diff` of the whole of `tree` (untracked files included) against `base`, using the trusted
    repository `repo`'s git metadata, never any in `tree`: a doer-controlled `.git/config` could make git
    run programs on this host. Writes nothing to either: a throwaway index and object store take the
    intermediate state."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        (Path(scratch) / "objects").mkdir()
        git_dir = (Path(repo) / ".git").resolve()
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index"), "GIT_OPTIONAL_LOCKS": "0",
               "GIT_OBJECT_DIRECTORY": str(Path(scratch) / "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(git_dir / "objects")}
        run = lambda *args: git(git_dir, f"--work-tree={Path(tree).resolve()}", *args, env=env, bare=True)
        run("read-tree", base)  # else tracked files that .gitignore matches would look deleted
        run("add", "--all")
        # No external diff tools, text conversion or color from the user's config: the output is a patch.
        return run("diff", "--cached", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color", *options, base)


def changed_paths(tree: Path, repo: Path, base: str) -> list[str]:
    return tree_diff(tree, repo, base, "--name-only").splitlines()


# --- the evaluator's in-loop tests, in the instance's own image ---------------------------------------

def _official(instance: dict) -> tuple[list[str], list[str], str]:
    """(environment setup, project reinstall, test command) from the instance's official eval script.
    The reinstall is made offline (the sandbox has no network; dependencies are already in the image),
    and the test command loses its trailing hidden test files."""
    lines = instance["eval_script"].splitlines()
    start = lines.index(_START_TESTS)
    reset = next(n for n, line in enumerate(lines) if line.startswith(f"git checkout {instance['base_commit']} "))
    setup = [line for line in lines[:reset] if line.strip() and not line.startswith(("#!", "set -"))
             and not line.startswith(_SETUP_SKIPPED)]
    hidden = " ".join(test_directives(instance["repo"], re.findall(r"^diff --git a/\S+ b/(\S+)",
                                                                    instance["test_patch"], re.M)))
    install = [line.replace("pip install ", "pip install --no-index --no-deps --no-build-isolation ", 1)
               for line in lines[:reset] if _PROJECT_INSTALL.match(line)]
    command = lines[start + 1]
    if not command.endswith(hidden):
        raise ValueError(f"unexpected test command for {instance['instance_id']}: {command}")
    return setup, install, command[:len(command) - len(hidden)].rstrip()


def test_directives(repo: str, files: Iterable[str]) -> list[str]:
    """How the instance's test runner names test files (SWE-bench's convention)."""
    directives = []
    for file in files:
        if file.endswith((".json", ".png", "csv", ".txt", ".md", ".jpg", ".jpeg", ".pkl", ".yml", ".yaml", ".toml")):
            continue
        if repo == "django/django":
            file = file.removesuffix(".py").removeprefix("tests/").replace("/", ".")
        directives.append(file)
    return directives


class SweBenchSandbox(ContainerSandbox):
    """Runs a command in the instance's official image with the workspace's change (relative to `repo`,
    the trusted checkout of base_commit) applied to its /testbed and, when the change needs it, the
    project reinstalled: the environment the final grading uses, with ContainerSandbox's isolation (no
    network, no capabilities, resource limits). The change goes in through stdin; nothing is mounted."""

    def __init__(self, instance: dict, repo: Path, runtime: str = "docker", *, memory: str = "8g",
                 cpus: float = 4.0, max_processes: int = 2048) -> None:
        super().__init__(instance["image"], runtime, memory=memory, cpus=cpus, max_processes=max_processes)
        self.repo = Path(repo)
        self._base = instance["base_commit"]
        self._setup, self._install, _ = _official(instance)

    def run(self, command: Sequence[str], workspace: Path, timeout_s: float) -> Completed:
        patch = tree_diff(workspace, self.repo, self._base, "--binary")
        steps = list(self._setup)
        if patch:
            steps.append(f"git apply --whitespace=nowarn - || {{ echo '{_PATCH_FAILED}'; exit 97; }}")
            if needs_reinstall(changed_paths(workspace, self.repo, self._base), self._install):
                log = "/tmp/pip-eval-install.log"
                steps.append(f"{{ {' && '.join(self._install)}; }} > {log} 2>&1 "
                             f"|| {{ echo '{_INSTALL_FAILED}'; tail -n 40 {log}; exit 98; }}")
        script = "\n".join([*steps, shlex.join(command)])
        completed = self._execute(lambda name: [self._runtime, "run", "--rm", "-i", "--name", name, *self._isolation,
                                                self._image, "bash", "-c", script], timeout_s, stdin=patch)
        # The evaluator's own failures, not the change's test results: the check fails closed as unmeasured.
        for code, marker in ((97, _PATCH_FAILED), (98, _INSTALL_FAILED)):
            if completed.returncode == code and marker in completed.output:
                raise RuntimeError(f"{marker} in {self._image}: {completed.output[-1500:]}")
        return completed


def needs_reinstall(paths: Iterable[str], install: Sequence[str]) -> bool:
    """A non-editable install never sees source changes; an editable one needs a rebuild only when
    compiled sources or the build configuration changed."""
    return bool(install) and (any(" -e " not in line for line in install) or any(
        path.endswith(_BUILD_INPUTS) or PurePosixPath(path).name in _BUILD_FILES for path in paths))


def is_runnable_test(path: str) -> bool:
    """A test module the instance's runner collects by default (test*.py or *_test.py)."""
    name = PurePosixPath(path).name
    return is_test_file(path) and name.endswith(".py") and (name.startswith("test") or name.endswith("_test.py"))


def test_runner(instance: dict, sandbox: SweBenchSandbox, timeout_s: float = 1800.0) -> TestRunner:
    """The instance's tests, scoped to the test modules the change touched (never the hidden ones),
    parsed with the instance's official log parser."""
    from swebench.harness.log_parsers import PARSER_REGISTRY
    from swebench.harness.utils import make_test_spec
    parse, spec = PARSER_REGISTRY[instance["log_parser"]], make_test_spec(instance)
    prefix, base = _official(instance)[2], instance["base_commit"]

    def command(root: Path, scope: Path) -> tuple[str, ...]:
        files = [f for f in changed_paths(scope, sandbox.repo, base) if is_runnable_test(f) and (Path(root) / f).is_file()]
        if not files:
            return ("true",)  # no tests in scope: zero tests ran, which FailToPass reports
        return ("bash", "-c", f"{prefix} {shlex.join(test_directives(instance['repo'], files))}")

    def outcomes(output: str) -> dict[str, Optional[bool]]:
        return {test: {"PASSED": True, "FAILED": False, "ERROR": False}.get(status)
                for test, status in parse(output, spec).items()}

    def executed(output: str) -> int:
        return sum(status in ("PASSED", "FAILED", "ERROR", "XFAIL") for status in parse(output, spec).values())

    return TestRunner(command, sandbox=sandbox, timeout_s=timeout_s, count_executed=executed, outcomes=outcomes)


_TESTBED = ("Run a bash command in the project's test environment (conda env 'testbed' active, cwd /testbed, "
            "your current changes applied, no network). Each call starts fresh: nothing persists between calls. "
            "Use it to reproduce the issue and run tests, e.g. `pytest -rA path/to/test_file.py`.")


# --- the run -----------------------------------------------------------------------------------------

def task_text(instance: dict) -> str:
    return (f"Resolve this issue in the {instance['repo']} repository. Change the source so the issue is fixed, "
            f"and add or update tests that prove it.\n\n{instance['problem_statement']}")


def baseline_of(out: Path, instance: dict) -> Path:
    """The instance's trusted checkout. Short: Windows path limits."""
    return out / "ws" / hashlib.sha1(instance["instance_id"].encode()).hexdigest()[:10] / "base"


def solve(instance: dict, runtime: Any, *, doer: str, reviewer: str, judge: str, out: Path,
          iterations: int, docker: str, arm: str = "pip") -> Outcome:
    from .copilot_sdk import CopilotDoer, copilot_agent, copilot_model, sandbox_tool
    baseline = baseline_of(out, instance)
    home = baseline.parent
    if not baseline.exists():
        home.mkdir(parents=True, exist_ok=True)
        checkout(instance, out / "mirrors", baseline)
    subprocess.run([docker, "pull", "--quiet", instance["image"]], capture_output=True, timeout=3600, check=True)
    sandbox = SweBenchSandbox(instance, baseline, docker)
    rubric = code_review_rubric(baseline, copilot_model(runtime, judge), runner=test_runner(instance, sandbox))
    revisions = home / f"run-{len(list(home.glob('run-*'))) + 1}"
    coder = CopilotDoer(runtime, doer, baseline=baseline, workspaces=revisions,
                        tools_for=lambda workspace: (sandbox_tool(sandbox, workspace, _TESTBED, name="run_in_testbed"),))
    if arm == "plain":
        return PlainAgent(coder, EvalEngine(rubric)).run(task_text(instance))
    agent = copilot_agent(runtime, arm, coder, rubric, reviewer, evidence=lambda a: code_diff(baseline, a),
                          work_dir=revisions / "plan", iterations=iterations, memory_dir=out / "memory",
                          project=instance["repo"])
    return agent.run(task_text(instance))


def records(instance: dict, outcome: Outcome, repo: Path) -> list[dict]:
    """One record per attempt (see trajectory.py), with the patch relative to base_commit."""
    patch = lambda artifact: tree_diff(artifact.workspace, repo, instance["base_commit"], "--binary")
    return [{"instance_id": instance["instance_id"], **row} for row in attempt_rows(outcome, patch)]


def run(args: argparse.Namespace) -> None:
    from .copilot_sdk import CopilotRuntime
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    trajectories = out / "trajectories.jsonl"
    # Resume: skip finished instances; retry those that errored (often infrastructure), replacing their rows.
    done = {row["instance_id"] for row in _read_jsonl(trajectories) if "error" not in row}
    instances = [i for i in load_instances(args.sample, args.seed, args.ids) if i["instance_id"] not in done]
    iterations = 1 if args.arm == "plain" else args.iterations
    (out / "run.json").write_text(json.dumps({"arm": args.arm, "doer": args.doer, "reviewer": args.reviewer or args.doer,
                                              "judge": args.judge, "iterations": iterations,
                                              "sample": args.sample, "seed": args.seed}, indent=2),
                                  encoding="utf-8")
    with stay_awake(), CopilotRuntime() as runtime:
        for number, instance in enumerate(instances, 1):
            print(f"[{number}/{len(instances)}] {instance['instance_id']}", flush=True)
            runtime.drain_usage()
            started = time.monotonic()
            try:
                outcome = solve(instance, runtime, doer=args.doer, reviewer=args.reviewer or args.doer,
                                judge=args.judge, out=out, iterations=iterations, docker=args.docker, arm=args.arm)
                rows = records(instance, outcome, baseline_of(out, instance))
            except Exception as error:  # one broken instance must not end the benchmark
                rows = [{"instance_id": instance["instance_id"], "attempt": 0, "error": repr(error)[:2000],
                         "patch": "", "final": True, "retained": False}]
            rows[-1]["usage"] = metered(runtime, started)  # spent either way: a failed instance's usage counts too
            replace_rows(trajectories, instance["instance_id"], rows)
            print(f"    {verdict_line(rows[-1])}", flush=True)
    write_predictions(out, iterations, f"{args.arm}-{args.doer}")


def replace_rows(path: Path, instance_id: str, rows: Sequence[dict]) -> None:
    """Replace an instance's rows in a JSONL file atomically, so an interruption never loses data."""
    kept = [row for row in _read_jsonl(path) if row["instance_id"] != instance_id]
    staging = path.with_suffix(".tmp")
    staging.write_text("".join(json.dumps(row) + "\n" for row in [*kept, *rows]), encoding="utf-8")
    os.replace(staging, path)


def write_predictions(out: Path, iterations: int, model: str) -> list[Path]:
    """predictions-attempt-N.jsonl: each instance's patch as of attempt N (an agent that stopped early,
    fired on the spot, keeps its last patch), and predictions-final.jsonl."""
    by_instance: dict[str, list[dict]] = {}
    for row in _read_jsonl(out / "trajectories.jsonl"):
        by_instance.setdefault(row["instance_id"], []).append(row)
    files = []
    for label in [*(f"attempt-{n}" for n in range(1, iterations + 1)), "final"]:
        path = out / f"predictions-{label}.jsonl"
        with path.open("w", encoding="utf-8") as file:
            for instance_id, rows in sorted(by_instance.items()):
                rows = sorted(rows, key=lambda r: r["attempt"])
                pick = rows[-1] if label == "final" else ([r for r in rows if r["attempt"] <= int(label[8:])] or rows)[-1]
                file.write(json.dumps({"instance_id": instance_id, "model_name_or_path": f"{model}-{label}",
                                       "model_patch": pick["patch"]}) + "\n")
        files.append(path)
    return files


def score(args: argparse.Namespace) -> None:
    """Grade every predictions file with the official harness, in a separate process (it changes the
    asyncio event-loop policy on import), then report the metrics."""
    out, official = Path(args.out), {}
    evaluation = out / "eval"
    evaluation.mkdir(exist_ok=True)
    for predictions in sorted(out.glob("predictions-*.jsonl")):
        label = predictions.stem.removeprefix("predictions-")
        run_id = f"{args.run_id}-{label}"
        subprocess.run([sys.executable, "-m", "swebench.harness.run_evaluation", "-d", DATASET, "-s", "test",
                        "-p", str(predictions.resolve()), "-id", run_id, "--max_workers", str(args.max_workers),
                        "--timeout", "1800"], cwd=evaluation, check=True)
        data = json.loads(next(evaluation.glob(f"*.{run_id}.json")).read_text(encoding="utf-8"))
        official[label] = {"resolved": data["resolved_instances"], "submitted": data["submitted_instances"],
                           "resolved_ids": data["resolved_ids"]}
    (out / "official.json").write_text(json.dumps(official, indent=2), encoding="utf-8")
    report(args)


def report(args: argparse.Namespace) -> None:
    """Write metrics.json and print it: from the run alone, plus resolution once `score` has run."""
    out = Path(args.out)
    official = json.loads((out / "official.json").read_text(encoding="utf-8")) \
        if (out / "official.json").exists() else None
    config = json.loads((out / "run.json").read_text(encoding="utf-8")) if (out / "run.json").exists() else {}
    result = {"config": config, **metrics(_read_jsonl(out / "trajectories.jsonl"), official)}
    (out / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


def _per(total: dict, count: int) -> Optional[dict]:
    return {name: value / count for name, value in total.items()} if count else None


def metrics(trajectories: Iterable[dict], official: Optional[dict] = None) -> dict:
    """The PiP approach's scorecard, in three parts:
    - success: how often the agent kept its job (the evaluator's verdict) and, once scored, how often the
      hidden tests pass (resolve rate, per attempt), and whether the first predicts the second. If
      retained work is not resolved more often, the evaluator rewards the wrong thing;
    - effort: attempts used, rewards, gates triggered;
    - cost: tokens, premium requests and time, in total, per instance, per role and per resolved issue."""
    rows = list(trajectories)
    finals = {row["instance_id"]: row for row in rows if row.get("final")}
    count = len(finals)
    retained = {i for i, row in finals.items() if row.get("retained")}
    attempted = [row for row in finals.values() if "error" not in row]
    resolved = set(official["final"]["resolved_ids"]) if official and "final" in official else None
    success: dict[str, Any] = {"retained_rate": len(retained) / count if count else None}
    if official:
        success["resolve_rate"] = {label: r["resolved"] / r["submitted"] if r["submitted"] else None
                                   for label, r in official.items()}
    if resolved is not None:
        both = len(retained & resolved)
        success["retained_vs_resolved"] = {
            "retained_resolved": both, "retained_unresolved": len(retained - resolved),
            "fired_resolved": len(resolved & set(finals) - retained),
            "fired_unresolved": count - len(retained | resolved & set(finals))}
        success["precision_of_retained"] = both / len(retained) if retained else None
        success["recall_of_retained"] = both / len(resolved) if resolved else None

    by_role: dict[str, dict] = {}
    for row in finals.values():
        for role, usage in final_usage(row).items():
            by_role[role] = add_usage(by_role.get(role, {}), usage)
    total = add_usage(*by_role.values())
    metered = [row for row in finals.values() if "usage" in row]
    walls = sorted(row["usage"]["wall_seconds"] for row in metered)
    cost = {
        "instances_metered": len(metered),
        "total": total, "per_instance": _per(total, len(metered)),
        "by_role": by_role,
        "share_by_role": {role: u.get("premium_requests", 0) / total["premium_requests"]
                          for role, u in by_role.items()} if total.get("premium_requests") else None,
        "wall_minutes": {"total": sum(walls) / 60, "mean": statistics.fmean(walls) / 60,
                         "median": statistics.median(walls) / 60,
                         "p90": walls[min(len(walls) - 1, int(0.9 * len(walls)))] / 60} if walls else None,
    }
    if resolved is not None:
        cost["per_resolved_instance"] = _per(total, len(resolved & {i for i, r in finals.items() if "usage" in r}))
        cost["per_retained_instance"] = _per(total, len(retained & {i for i, r in finals.items() if "usage" in r}))

    gates: dict[str, int] = {}
    for row in rows:
        if row.get("gate"):
            gates[row["gate"]] = gates.get(row["gate"], 0) + 1
    effort = {
        "attempts_mean": statistics.fmean(row["attempt"] for row in attempted) if attempted else None,
        "final_attempt": {str(n): sum(row["attempt"] == n for row in attempted)
                          for n in sorted({row["attempt"] for row in attempted})},
        "retained_at_attempt": {str(n): sum(row["attempt"] == n for row in attempted if row.get("retained"))
                                for n in sorted({row["attempt"] for row in attempted})},
        "final_reward_mean": statistics.fmean(row["reward"] for row in attempted) if attempted else None,
        "gates_triggered": gates,
    }
    return {"instances": count, "errors": count - len(attempted), "success": success, "effort": effort,
            "cost": cost}


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if path.exists() else []


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m stakes.swe_bench", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    solve_parser = commands.add_parser("run", help="solve instances with the PiP agent")
    solve_parser.add_argument("--doer", required=True, help="Copilot model for the doer, e.g. claude-sonnet-5")
    solve_parser.add_argument("--reviewer", help="Copilot model for the team (default: the doer's)")
    solve_parser.add_argument("--judge", required=True, help="Copilot model for the judge; must be another vendor")
    solve_parser.add_argument("--sample", type=int, default=62)
    solve_parser.add_argument("--seed", type=int, default=0)
    solve_parser.add_argument("--ids", nargs="*", default=(), help="specific instance ids instead of a sample")
    solve_parser.add_argument("--iterations", type=int, default=3)
    solve_parser.add_argument("--arm", choices=("pip", "pip-plan", "plain"), default="pip",
                              help="pip: the PiP agent; pip-plan: the PiP agent planning first (planning.py); plain: the control (the same doer, issue only, one attempt)")
    solve_parser.add_argument("--docker", default="docker")
    solve_parser.add_argument("--out", required=True, help="output directory (keep the path short on Windows)")
    solve_parser.set_defaults(handler=run)
    score_parser = commands.add_parser("score", help="grade predictions with the official harness")
    score_parser.add_argument("--out", required=True)
    score_parser.add_argument("--run-id", default="pip")
    score_parser.add_argument("--max-workers", type=int, default=4)
    score_parser.set_defaults(handler=score)
    report_parser = commands.add_parser("metrics", help="success, effort and cost so far (resolution once scored)")
    report_parser.add_argument("--out", required=True)
    report_parser.set_defaults(handler=report)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="    %(levelname)s %(name)s: %(message)s")
    args.handler(args)


if __name__ == "__main__":
    main()
