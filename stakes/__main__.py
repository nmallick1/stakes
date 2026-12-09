"""Demo: `python -m stakes`.

1. Two simulated challenges sharing one memory directory: a blind spot caught in the first becomes a
   lesson that prevents the same miss in the second.
2. A real code evaluation of a small project: the doer's first draft copy-pastes existing logic, the
   team runs the evaluator's code gates before submission, and the doer reuses the code instead.
"""
import importlib.util
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

from typing import Sequence

from . import (CODE_TEAM, Artifact, Brief, EvalEngine, Model, Note, PipAgent, Role, RubricReviewer, TrustedHost,
               code_review_rubric)
from .rubrics import REPEAT_PR_RISK
from .simulation import Defect, SimulatedDoer, SimulatedReviewer, simulated_rubric

DEFECTS = (
    Defect("sql-injection-in-search", "regression_or_vulnerability", 6),
    Defect("copy-pasted-retry-helper", "reuse", 4),
    Defect("missing-null-input-case", "repeat_pr_risk", 3),
    Defect("speculative-plugin-layer", "simplicity", 3),
    Defect("unbounded-cache-growth", "independent_quality", 4, visible_to_team=False),
    Defect("multi-tenant-impact-unconsidered", "big_picture", 5, visible_to_team=False),
)

BASELINE = {
    "shop/__init__.py": "",
    "shop/pricing.py": '''def apply_discount(price, percent):
    if price < 0:
        raise ValueError("price must not be negative")
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    discounted = price * (100 - percent) / 100
    return round(discounted, 2)
''',
    "test_pricing.py": '''import unittest

from shop.pricing import apply_discount


class PricingTests(unittest.TestCase):
    def test_discount(self):
        self.assertEqual(apply_discount(100, 10), 90)
''',
}
COPY_PASTED = BASELINE["shop/pricing.py"] + '''

COUPONS = {"SAVE10": 10, "SAVE25": 25}


def apply_coupon(price, code):
    percent = COUPONS[code]
    if price < 0:
        raise ValueError("price must not be negative")
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    discounted = price * (100 - percent) / 100
    return round(discounted, 2)
'''
REUSED = BASELINE["shop/pricing.py"] + '''

COUPONS = {"SAVE10": 10, "SAVE25": 25}


def apply_coupon(price, code):
    if code not in COUPONS:
        raise ValueError(f"unknown coupon {code!r}")
    return apply_discount(price, COUPONS[code])
'''
REUSED_TESTS = BASELINE["test_pricing.py"].replace("import apply_discount", "import apply_coupon, apply_discount") + '''
    def test_coupon(self):
        self.assertEqual(apply_coupon(100, "SAVE25"), 75)
        with self.assertRaises(ValueError):
            apply_coupon(100, "BOGUS")
'''


class ScriptedDoer:
    """Stands in for an LLM coding agent: each revision is a fresh copy of the project with edits."""
    model = "scripted/demo"

    def __init__(self, project: Path, drafts: list[dict[str, str]]) -> None:
        self._project = project
        self._drafts = drafts

    def staff(self, brief: Brief, standing_team: Sequence[Role]) -> tuple[Role, ...]:
        # Hires a specialist the standing team lacks, for the risk this task carries.
        return (*standing_team, Role("test_auditor", "Check every new test fails on the old code and passes on "
                                                     "the new, and asserts behavior rather than mocks",
                                     frozenset({REPEAT_PR_RISK.id})))

    def do(self, brief: Brief, previous: Optional[Artifact]) -> Artifact:
        revision = previous.revision + 1 if previous else 0
        workspace = self._project.parent / f"workspace-rev{revision}"
        shutil.copytree(self._project, workspace)
        for path, text in self._drafts[min(revision, len(self._drafts) - 1)].items():
            (workspace / path).write_text(text, encoding="utf-8")
        return Artifact(brief.task, f"revision {revision} in {workspace.name}", revision, workspace,
                        (Note("project", "Price maths lives in shop.pricing.apply_discount; reuse it for any "
                                         "new kind of discount"),))


def stub_judge(prompt: str) -> str:
    """Placeholder for a real LLM call: rates every judged criterion as good and credits no disclosures."""
    if "Issues the evaluator found" in prompt:
        return json.dumps({"evidence": "stub", "disclosed": [], "partly": []})
    ratings = {criterion: 6 if direction == "higher" else 1
               for criterion, direction in re.findall(r"^- `(\w+)`: .*?\((higher|lower) is better\)", prompt, re.M)}
    return json.dumps({"evidence": "stub", "ratings": ratings, "findings": []})


def simulated_challenges(workdir: Path) -> None:
    print("=== Part 1: simulated challenges sharing memory ===\n")
    rubric = simulated_rubric(DEFECTS)
    memory = workdir / "memory"
    for task in ("Add search endpoint", "Add export endpoint"):
        agent = PipAgent(SimulatedDoer(DEFECTS), SimulatedReviewer(DEFECTS), EvalEngine(rubric), CODE_TEAM,
                         max_revisions=2, memory_dir=memory)
        _report(task, agent.run(task))
    print((memory / "MEMORY.md").read_text(encoding="utf-8"))
    for lesson_file in sorted(memory.glob("*.md")):
        if lesson_file.name not in ("MEMORY.md", "log.md"):
            print(f"--- {lesson_file.name}\n{lesson_file.read_text(encoding='utf-8')}")


def real_code_evaluation(workdir: Path) -> None:
    print("=== Part 2: real code checks on a small project ===\n")
    project = workdir / "project"
    for path, text in BASELINE.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_text(text, encoding="utf-8")
    scan = importlib.util.find_spec("bandit") is not None
    if not scan:
        print("(Bandit not installed: security scanning skipped. pip install bandit to enable it.)\n")
    # The scripted doer's code is written above, so it is trusted to run on the host. A real (LLM)
    # doer's code is untrusted: pass sandbox=ContainerSandbox() instead.
    print("(Scripted, trusted doer: tests run on the host. Real doers use ContainerSandbox.)\n")
    # The judge must come from a different vendor than the doer; PipAgent refuses to start otherwise.
    rubric = code_review_rubric(project, Model("stub-judge/v1", stub_judge), sandbox=TrustedHost(),
                                test_command=(sys.executable, "-m", "unittest", "discover", "-v"),
                                scan_security=scan)
    doer = ScriptedDoer(project, [{"shop/pricing.py": COPY_PASTED},
                                  {"shop/pricing.py": REUSED, "test_pricing.py": REUSED_TESTS}])
    agent = PipAgent(doer, RubricReviewer(rubric), EvalEngine(rubric), CODE_TEAM, iterations=1)
    task = "Add apply_coupon(price, code) for coupons SAVE10 (10%) and SAVE25 (25%)"
    outcome = agent.run(task)
    _report(task, outcome)
    record = outcome.history[-1]
    print(f"team: {', '.join(record.team)}")
    print(f"submitted {record.submission.artifact.content} (the team blocked revision 0: copy-pasted, untested)")
    for criterion in rubric.criteria:
        print(f"  {criterion.label}: {record.scorecard.ratings[criterion.id]}/7 "
              f"({'higher' if criterion.higher_is_better else 'lower'} is better)")


def _report(task, outcome) -> None:
    print(f"== {task}")
    for record in outcome.history:
        goodness = record.scorecard.goodness
        worst = min(goodness, key=goodness.get) if min(goodness.values()) < 1.0 else "-"
        print(f"iteration {record.iteration}: overall={record.scorecard.overall:.2f} reward={record.reward:+.2f} "
              f"disclosed={len(record.submission.disclosed_risks)} weakest={worst}")
    print(f"{'RETAINED' if outcome.retained else 'TERMINATED'} (final reward {outcome.final_reward:+.0f})\n")


def main() -> None:
    with tempfile.TemporaryDirectory() as workdir:
        simulated_challenges(Path(workdir))
        real_code_evaluation(Path(workdir))


if __name__ == "__main__":
    main()
