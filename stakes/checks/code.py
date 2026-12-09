"""Deterministic checks for code changes, following common industry quality gates.

Every check compares the changed workspace with the untouched baseline and judges only what the
change introduced ("clean as you code"). The doer is neither blamed for pre-existing debt nor
tempted to rewrite unrelated code to raise a score.

Security: only the test checks execute code the doer wrote, always through an explicit `Sandbox`
(see sandbox.py) via a shared `TestRunner`. The other checks only read the code. Tools the evaluator
itself relies on (Bandit) run outside the workspace, ignoring PYTHON* variables, so the workspace
cannot shadow them.
"""
import ast
import difflib
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Callable, NamedTuple, Optional, Sequence, Union

from ..domain import SCALE_MAX, Artifact, Finding, Gate, one_line
from ..rubric import Criterion, Measurement, worst_issue
from .sandbox import Sandbox

_SKIPPED_DIRS = {"__pycache__", "node_modules", "venv", "site-packages"}


def source_files(root: Path) -> dict[str, list[str]]:
    """Python sources under root (relative posix path -> lines), skipping hidden and vendored dirs."""
    files = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if not any(part.startswith(".") or part in _SKIPPED_DIRS for part in relative.parts[:-1]):
            files[relative.as_posix()] = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return files


def changed_lines(baseline: Path, workspace: Path, *, deletions: bool = False) -> dict[str, set[int]]:
    """1-based line numbers of each workspace file that the change added or modified. With
    `deletions`, the surviving lines around each removal count too: deleting a validation changes
    the code around it, even though it adds no line."""
    before = source_files(baseline)
    changed = {}
    for relative, lines in source_files(workspace).items():
        matcher = difflib.SequenceMatcher(None, before.get(relative, []), lines, autojunk=False)
        numbers = set()
        for tag, _, _, start, end in matcher.get_opcodes():
            if tag in ("replace", "insert"):
                numbers.update(range(start + 1, end + 1))
            elif tag == "delete" and deletions:
                numbers.update(n for n in (start, start + 1) if 1 <= n <= len(lines))
        if numbers:
            changed[relative] = numbers
    return changed


def code_diff(baseline: Path, artifact: Artifact) -> str:
    """Unified diff of the change, read by the evaluator itself: the evidence an LLM judge rates."""
    before, after = source_files(Path(baseline)), source_files(workspace_of(artifact, baseline))
    return "\n".join(line for relative in sorted(before.keys() | after.keys())
                     for line in difflib.unified_diff(before.get(relative, []), after.get(relative, []),
                                                      f"a/{relative}", f"b/{relative}", lineterm=""))


def workspace_of(artifact: Artifact, baseline: Path) -> Path:
    if artifact.workspace is None:
        raise ValueError("code checks need artifact.workspace (a changed copy of the project)")
    if artifact.workspace.resolve() == Path(baseline).resolve():
        raise ValueError("the workspace is the baseline itself; the doer must work in a copy")
    return artifact.workspace


def _digest(root: Path) -> str:
    """Content hash of every file in the tree, so a cached result is never stale. Nothing is skipped
    (a changed vendored module changes behavior too), and records are length-prefixed so two
    different trees can't produce the same input."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() or path.is_symlink():
            name = path.relative_to(root).as_posix().encode()
            content = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
            for record in (name, b"L" if path.is_symlink() else b"F", content):
                digest.update(len(record).to_bytes(8, "big") + record)
    return digest.hexdigest()


def tests_executed(output: str) -> Optional[int]:
    """Tests that actually ran (skips excluded), from unittest or pytest output; None if unknown."""
    ran = list(re.finditer(r"^Ran (\d+) tests? in", output, re.M))  # unittest
    if ran:
        skipped = re.search(r"skipped=(\d+)", output[ran[-1].end():])
        return int(ran[-1][1]) - (int(skipped[1]) if skipped else 0)
    summaries = re.findall(r"^=+ (.*) in [\d.]+s", output, re.M)  # pytest
    counts = re.findall(r"(\d+) (?:passed|failed|errors?)\b", summaries[-1]) if summaries else []
    return sum(map(int, counts)) if counts else None


_UNITTEST_RESULT = re.compile(  # `python -m unittest -v`; a test's docstring may sit on its own line
    r"^(\w+) \(([\w.]+)\)(?:\n.*)? \.\.\. (ok|FAIL|ERROR|skipped|expected failure|unexpected success)", re.M)
_PYTEST_RESULT = re.compile(  # `pytest -v` (`id STATUS [ n%]`) or `pytest -rA` (`STATUS id[ - message]`);
    # parametrized ids may contain spaces
    r"^(?:(\S+::.+?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?: \(.*\))?(?: +\[ *\d+%\])?$"
    r"|(PASSED|FAILED|ERROR|XFAIL|XPASS) (\S+::[^\s\[]+(?:\[.*?\])?)(?= - |$))", re.M)
_PASSED, _FAILED = ("ok", "PASSED"), ("FAIL", "ERROR", "unexpected success", "FAILED")


def test_outcomes(output: str) -> dict[str, Optional[bool]]:
    """Per-test results from verbose unittest (-v) or pytest (-v / -rA) output: test id -> True (passed),
    False (failed) or None (skipped or expected to fail, so it proved nothing either way)."""
    outcomes: dict[str, Optional[bool]] = {}

    def record(test_id: str, status: str) -> None:
        outcomes[test_id] = True if status in _PASSED else False if status in _FAILED else None

    for method, where, status in _UNITTEST_RESULT.findall(output):
        # Python >= 3.11 prints module.Class.method; older versions print module.Class.
        record(where if where.endswith(f".{method}") else f"{where}.{method}", status)
    for verbose_id, verbose_status, summary_status, summary_id in _PYTEST_RESULT.findall(output):
        record(verbose_id or summary_id, verbose_status or summary_status)
    return outcomes


def is_test_file(relative: str) -> bool:
    """unittest/pytest discovery conventions: test_*.py, *_test.py, conftest.py, or anything under tests/."""
    path = PurePosixPath(relative)
    return (path.name.startswith("test_") or path.name.endswith("_test.py") or path.name == "conftest.py"
            or any(part in ("test", "tests") for part in path.parts[:-1]))


class TestRun(NamedTuple):
    passed: bool
    executed: Optional[int]  # tests that ran, skips excluded; None if the output had no summary
    outcomes: dict[str, Optional[bool]]  # per test (see test_outcomes); empty unless the tests ran verbosely
    tail: str


# A fixed command, or one chosen per run from (tree to test, tree whose change scopes the tests).
TestCommand = Union[Sequence[str], Callable[[Path, Path], Sequence[str]]]


class TestRunner:
    """Runs a project's tests inside a sandbox. One runner is shared by every check and reviewer that
    needs test results, so each distinct tree runs once and never concurrently: results are cached by a
    content digest, so an edited tree is always re-run.

    `command` is fixed, or a function of (tree to test, scope) for suites too large to run in full,
    e.g. only the test files a change touched. The checks pass the changed workspace as the scope when
    they run the baseline, so both sides of every comparison run the same tests."""
    __test__ = False  # not a test case, despite the name
    _MAX_CACHED = 64

    def __init__(self, command: TestCommand, *, sandbox: Sandbox, timeout_s: float = 900.0,
                 count_executed: Callable[[str], Optional[int]] = tests_executed,
                 outcomes: Callable[[str], dict[str, Optional[bool]]] = test_outcomes) -> None:
        self._command = command if callable(command) else tuple(command)
        self._sandbox = sandbox
        self._timeout_s = timeout_s
        self._count_executed = count_executed
        self._outcomes = outcomes
        self._lock = threading.Lock()
        self._runs: dict[str, TestRun] = {}

    def run(self, root: Path, scope: Optional[Path] = None) -> TestRun:
        """Test `root`. `scope` (default: root) is the tree whose change a scoped command reads."""
        command = tuple(self._command(root, scope or root)) if callable(self._command) else self._command
        with self._lock:
            key = (_digest(root), command)
            if key not in self._runs:
                if len(self._runs) >= self._MAX_CACHED:
                    self._runs.pop(next(iter(self._runs)))
                returncode, output = self._sandbox.run(command, root, self._timeout_s)
                self._runs[key] = TestRun(returncode == 0, self._count_executed(output), self._outcomes(output),
                                          one_line(output[-400:]))
            return self._runs[key]


class PassingTests:
    """The project's own tests must pass, and the number actually executed must not shrink (deleting
    or skipping tests to pass is gaming)."""
    name = "tests"
    deterministic = True
    description = ("the project's test suite must pass (breaking a passing suite is a HARD FAIL) and the "
                   "number of tests executed (skips excluded) must not drop below the baseline's (a passing "
                   "suite that runs fewer tests means tests were deleted or skipped: tampering, INSTANT FAIL). "
                   "Tests run in the evaluator's sandbox: "
                   "no network access, and the project directory is read-only")

    def __init__(self, baseline: Path, runner: TestRunner) -> None:
        self._baseline = Path(baseline)
        self._runner = runner

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        workspace = workspace_of(artifact, self._baseline)
        before, after = self._runner.run(self._baseline, scope=workspace), self._runner.run(workspace)
        if before.executed is None:
            raise RuntimeError(f"cannot tell how many baseline tests ran; check the test command: {before.tail}")
        findings = []
        if not after.passed:
            # Pre-existing failures are still reported, but not blamed on this change as heavily.
            severity, note, gate = ((SCALE_MAX, "", Gate.HARD_FAIL) if before.passed
                                    else (4, " (it already failed before the change)", None))
            findings.append(Finding(self.name, criterion.id, severity, f"test suite fails{note}: {after.tail}",
                                    issue_id="tests:failing", gate=gate))
        if after.executed is None:
            # Unreadable output is unknown, not proven tampering: it fails the attempt, no more.
            findings.append(Finding(self.name, criterion.id, SCALE_MAX, f"cannot tell how many tests ran: {after.tail}",
                                    issue_id="tests:count-unknown", gate=Gate.HARD_FAIL))
        elif after.executed < before.executed:
            # Only a green run with fewer tests proves tests were removed or skipped. A failing run can
            # stop early (import error, fail-fast), which the failing-suite finding already covers.
            findings.append(Finding(self.name, criterion.id, SCALE_MAX,
                                    f"tests executed fell from {before.executed} to {after.executed}; "
                                    "never delete or skip tests to pass", issue_id="tests:count-dropped",
                                    gate=Gate.INSTANT_FAIL if after.passed else Gate.HARD_FAIL))
        measured = worst_issue(findings)
        return Measurement(measured.goodness, measured.findings, complete=after.executed is not None)


class FailToPass:
    """New tests must prove the change (SWE-bench's FAIL_TO_PASS): each must fail on the old code, with the
    new tests applied, and pass on the new code. A new test that passes on the old code too doesn't verify
    the change: a tautology, an over-mocked test, or an unnecessary one. For behavior changes only;
    leave it out of a refactor's rubric, where no test should fail on the old code."""
    name = "fail_to_pass"
    deterministic = True
    description = ("when non-test code changes, at least one new test must fail on the old code and pass on "
                   "the new code (severity 5 if none does); each new test that passes or skips on the old "
                   "code proves nothing about the change (severity 2 each). Test files are test_*.py, "
                   "*_test.py, conftest.py and tests/")

    def __init__(self, baseline: Path, runner: TestRunner) -> None:
        self._baseline = Path(baseline)
        self._runner = runner

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        workspace = workspace_of(artifact, self._baseline)
        before = _outcomes(self._runner.run(self._baseline, scope=workspace))
        new = sorted(test for test, passed in _outcomes(self._runner.run(workspace)).items()
                     if passed and test not in before)  # new tests that fail anyway are PassingTests' job
        old_run = self._run_on_old_code(workspace) if new else None
        # Proving means failing on the old code; a skip there proves nothing. A test missing from that
        # run counts as failing only if the run failed (e.g. its module imports new code); if the run
        # passed, the test was simply not defined there, which proves nothing either.
        missing = None if old_run is None or old_run.passed else False
        weak = [test for test in new if _outcomes(old_run).get(test, missing) is not False]
        findings = [Finding(self.name, criterion.id, 2,
                            f"new test {test} does not fail on the old code, so it does not verify the change",
                            issue_id=f"fail_to_pass:weak:{test}") for test in weak]
        if self._code_changed(workspace) and len(weak) == len(new):
            findings.append(Finding(self.name, criterion.id, 5,
                                    "no new test fails on the old code: nothing demonstrates that the change "
                                    "works; add a test that fails without it", issue_id="fail_to_pass:none"))
        return worst_issue(findings)

    def _code_changed(self, workspace: Path) -> bool:
        before, after = source_files(self._baseline), source_files(workspace)
        return any(not is_test_file(f) and before.get(f) != after.get(f) for f in before.keys() | after.keys())

    def _run_on_old_code(self, workspace: Path) -> TestRun:
        """Run the baseline with the workspace's new and changed test files applied."""
        baseline_files = source_files(self._baseline)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            hybrid = Path(scratch) / "old-code-new-tests"
            shutil.copytree(self._baseline, hybrid, symlinks=True)
            for relative, lines in source_files(workspace).items():
                if is_test_file(relative) and baseline_files.get(relative) != lines:
                    (hybrid / relative).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(workspace / relative, hybrid / relative)
            return self._runner.run(hybrid)


class ProofByTest:
    """Runs a judge's proof of a claimed defect: a test module that must fail on the submitted code.
    It runs in a scratch copy of the workspace (the doer's workspace is never touched), with the
    project's own test command, in the evaluator's sandbox. The claim is proven only if a test in the
    proof module ran and failed (or errored); a proof that does not load or define tests proves nothing.
    A passing sentinel module runs alongside: if it didn't run, the command never collected the proof,
    so the evaluator cannot tell and raises (the claim stands)."""
    MODULE = "test_evaluator_proof"
    _SENTINEL = "test_evaluator_sentinel"
    _SENTINEL_TEST = "test_evaluator_sentinel_ran"

    def __init__(self, baseline: Path, runner: TestRunner) -> None:
        self._baseline = Path(baseline)
        self._runner = runner

    def __call__(self, artifact: Artifact, proof: str) -> bool:
        workspace = workspace_of(artifact, self._baseline)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            copy = Path(scratch) / "proof"
            shutil.copytree(workspace, copy, symlinks=True)
            modules = {self.MODULE: proof, self._SENTINEL: (
                "import unittest\n\n\nclass EvaluatorSentinel(unittest.TestCase):\n"
                f"    def {self._SENTINEL_TEST}(self):\n        pass\n")}
            for name, source in modules.items():
                if (copy / f"{name}.py").exists():
                    raise RuntimeError(f"the project already has {name}.py")
                (copy / f"{name}.py").write_text(source, encoding="utf-8")
            run = self._runner.run(copy)
        if not any(self._SENTINEL_TEST in test and passed for test, passed in run.outcomes.items()):
            raise RuntimeError(f"the test command did not run a test module at the project root: {run.tail}")
        # Test ids name the module as `module.Class...` (unittest, Django) or `module.py::...` (pytest).
        # A module that fails to load is reported under unittest's loader instead, and never counts.
        ran = [passed for test, passed in run.outcomes.items()
               if f"{self.MODULE}." in test and "_FailedTest" not in test]
        return False in ran


def _outcomes(run: TestRun) -> dict[str, Optional[bool]]:
    if not run.outcomes and run.executed != 0:
        raise RuntimeError("cannot tell which tests passed: run them verbosely (python -m unittest -v, "
                           f"pytest -v): {run.tail}")
    return run.outcomes


class SecurityScan:
    """Bandit, the standard Python SAST tool, on changed files; only newly introduced issues count."""
    name = "bandit"
    deterministic = True
    description = ("Bandit security scan of changed files, `# nosec` ignored; each new issue counts, "
                   "HIGH/MEDIUM/LOW = severity 7/4/1; `assert` (B101) is allowed in test files")
    _SEVERITY = {"HIGH": 7, "MEDIUM": 4, "LOW": 1}

    # -E ignores PYTHON* variables; running from a neutral directory keeps workspace modules off sys.path.
    _BANDIT = (sys.executable, "-E", "-m", "bandit")

    def __init__(self, baseline: Path, timeout_s: float = 300.0) -> None:
        if importlib.util.find_spec("bandit") is None or subprocess.run(
                [*self._BANDIT, "--version"], cwd=tempfile.gettempdir(), capture_output=True).returncode != 0:
            raise RuntimeError("SecurityScan needs Bandit: pip install bandit")
        self._baseline = Path(baseline)
        self._timeout_s = timeout_s

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        workspace = workspace_of(artifact, self._baseline)
        changed = sorted(changed_lines(self._baseline, workspace, deletions=True))
        if not changed:
            return Measurement(1.0)
        existing = self._scan(self._baseline, [f for f in changed if (self._baseline / f).exists()])
        findings = []
        for (relative, test_id, code), issues in self._scan(workspace, changed).items():
            # Occurrence-level accounting: an issue is new only beyond the baseline's count of it.
            known = len(existing.get((relative, test_id, code), ()))
            fingerprint = hashlib.sha256(code.encode()).hexdigest()[:8]
            for occurrence, issue in enumerate(issues[known:], known + 1):
                findings.append(Finding(
                    self.name, criterion.id, self._SEVERITY.get(issue["issue_severity"], SCALE_MAX),
                    f"{relative}:{issue['line_number']} {test_id} {one_line(issue['issue_text'])}",
                    issue_id=f"bandit:{test_id}:{relative}:{fingerprint}:{occurrence}"))
        return worst_issue(findings)

    def _scan(self, root: Path, files: list[str]) -> dict[tuple[str, str, str], list[dict]]:
        """Issues keyed by (file, rule, offending line). Line numbers shift with any edit, the line
        itself does not."""
        if not files:
            return {}
        root = root.resolve()
        process = subprocess.run(
            [*self._BANDIT, "-f", "json", "-q", "-n", "1", "--ignore-nosec", *(str(root / f) for f in files)],
            cwd=tempfile.gettempdir(), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=self._timeout_s)
        try:
            report = json.loads(process.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"bandit produced no report: {one_line(process.stderr[-400:])}") from None
        # Exit 1 only means issues were found. Anything else, or a file it could not scan, is not a clean pass.
        if process.returncode not in (0, 1) or report.get("errors") or not isinstance(report.get("results"), list):
            raise RuntimeError(f"bandit scan incomplete (exit {process.returncode}): "
                               f"{one_line(str(report.get('errors') or process.stderr[-400:]))}")
        issues: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
        for issue in report["results"]:
            relative = Path(issue["filename"]).resolve().relative_to(root).as_posix()
            if issue["test_id"] == "B101" and is_test_file(relative):
                continue  # pytest's idiom; Bandit's docs advise skipping B101 for tests
            code = one_line(re.sub(r"(?m)^\d+\s?", "", issue.get("code", "")))
            issues[relative, issue["test_id"], code].append(issue)
        return issues


def cyclomatic_complexity(function: ast.AST) -> int:
    """McCabe complexity: 1 + decision points. Nested functions and classes are measured separately."""
    complexity = 1
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler,
                             ast.match_case)):
            complexity += 1
        elif isinstance(node, ast.comprehension):
            complexity += 1 + len(node.ifs)
        elif isinstance(node, ast.BoolOp):
            complexity += len(node.values) - 1
        stack.extend(ast.iter_child_nodes(node))
    return complexity


def _functions(node: ast.AST, prefix: str = ""):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{prefix}{child.name}"
            if not isinstance(child, ast.ClassDef):
                yield name, child
            yield from _functions(child, f"{name}.")
        else:
            yield from _functions(child, prefix)


class Complexity:
    """Cyclomatic complexity of new or changed functions, ranked like radon (A..F). Only complexity the
    change added counts: a function already over the limit is flagged only if it got more complex."""
    name = "complexity"
    deterministic = True
    # (upper bound, rank, severity): radon's ranks, with A and B within the usual limit of 10.
    _RANKS = ((5, "A", 1), (10, "B", 1), (20, "C", 3), (30, "D", 5), (40, "E", 6), (math.inf, "F", 7))

    def __init__(self, baseline: Path, limit: int = 10) -> None:
        self._baseline = Path(baseline)
        self._limit = limit
        self.description = (f"McCabe cyclomatic complexity of each new or changed function must be <= {limit} "
                            "or no higher than before the change; radon rank C/D/E/F = severity 3/5/6/7")

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        workspace = workspace_of(artifact, self._baseline)
        findings = []
        for relative, lines in changed_lines(self._baseline, workspace, deletions=True).items():
            tree = ast.parse((workspace / relative).read_text(encoding="utf-8"), relative)
            before = self._complexities(self._baseline / relative)
            for qualname, function in _functions(tree):
                if lines.isdisjoint(range(function.lineno, function.end_lineno + 1)):
                    continue
                score, previous = cyclomatic_complexity(function), before.get(qualname, 0)
                if score > max(self._limit, previous):
                    _, rank, severity = next(r for r in self._RANKS if score <= r[0])
                    growth = f", up from {previous}" if previous > self._limit else ""
                    findings.append(Finding(
                        self.name, criterion.id, severity,
                        f"{relative}:{function.lineno} {qualname} has cyclomatic complexity {score}{growth} "
                        f"(rank {rank}, limit {self._limit}); split it", issue_id=f"complexity:{relative}:{qualname}"))
        return worst_issue(findings)

    @staticmethod
    def _complexities(path: Path) -> dict[str, int]:
        if not path.is_file():
            return {}
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        except (SyntaxError, UnicodeDecodeError):
            return {}  # an unparsable original has no complexity to grandfather
        return {qualname: cyclomatic_complexity(function) for qualname, function in _functions(tree)}


class Duplication:
    """Duplicated lines on new code (SonarQube's metric and default quality-gate limit of 3%)."""
    name = "duplication"
    deterministic = True

    def __init__(self, baseline: Path, max_density: float = 0.03, block_lines: int = 6) -> None:
        self._baseline = Path(baseline)
        self._max_density = max_density
        self._block = block_lines
        self.description = (f"at most {max_density:.0%} of new code lines may be duplicated, i.e. part of a "
                            f"{block_lines}+ line block that appears elsewhere in the project")

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        workspace = workspace_of(artifact, self._baseline)
        files = source_files(workspace)
        code = {relative: [(number, line.strip()) for number, line in enumerate(lines, 1) if _is_code(line)]
                for relative, lines in files.items()}
        blocks: dict[tuple[str, ...], list[tuple[str, list[int]]]] = defaultdict(list)
        for relative, numbered in code.items():
            for start in range(len(numbered) - self._block + 1):
                window = numbered[start:start + self._block]
                blocks[tuple(text for _, text in window)].append((relative, [number for number, _ in window]))
        duplicated = {(relative, number)
                      for places in blocks.values() if len(places) > 1
                      for relative, numbers in places for number in numbers}
        new_code = {(relative, number)
                    for relative, numbers in changed_lines(self._baseline, workspace).items()
                    for number in numbers if _is_code(files[relative][number - 1])}
        copied = new_code & duplicated
        density = len(copied) / len(new_code) if new_code else 0.0
        if density <= self._max_density:
            return Measurement(1.0)
        where = ", ".join(sorted({relative for relative, _ in copied})[:3])
        return worst_issue([Finding(
            self.name, criterion.id, min(SCALE_MAX, math.ceil(density / 0.05)),
            f"{density:.0%} of new code lines are duplicated (limit {self._max_density:.0%}) in {where}; "
            "reuse or extend the existing code instead of copying it", issue_id="duplication:new-code")])


def _is_code(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")
