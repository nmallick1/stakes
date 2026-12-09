"""Ready-made rubrics and the teams that cover them. Any other rubric can be injected the same way."""
from dataclasses import replace
from pathlib import Path
from typing import Optional, Sequence

from .checks import (Complexity, Duplication, FailToPass, JudgedDisclosure, JudgePanel, PassingTests, PiiExposure,
                     ProofByTest, Readability, Sandbox, SecurityScan, TestRunner, code_diff)
from .models import Model
from .roles import Role
from .rubric import Check, Criterion, Rubric

# Code review: the eight PiP metrics. Checks are attached by code_review_rubric() for a given project.
REPEAT_PR_RISK = Criterion("repeat_pr_risk", "Likelihood of a repeat PR (incomplete/improper implementation)", False)
REGRESSION_OR_VULNERABILITY = Criterion("regression_or_vulnerability",
                                        "Regressions or security vulnerabilities introduced", False)
BIG_PICTURE = Criterion("big_picture", "Big-picture and trade-off consideration")
ENGINEERING_DEBT = Criterion("engineering_debt", "Engineering debt added", False)
REUSE = Criterion("reuse", "Proper reuse/extension of existing code (no shortcuts)")
INDEPENDENT_QUALITY = Criterion("independent_quality",
                                "Independently evaluated quality, robustness, scalability, maintainability")
BLIND_SPOTS = Criterion("blind_spots", "Blind spots identified")
SIMPLICITY = Criterion("simplicity", "Focus on simplicity")
CODE_REVIEW_CRITERIA = (REPEAT_PR_RISK, REGRESSION_OR_VULNERABILITY, BIG_PICTURE, ENGINEERING_DEBT, REUSE,
                        INDEPENDENT_QUALITY, BLIND_SPOTS, SIMPLICITY)


def code_checks(project: Path, *, sandbox: Optional[Sandbox] = None,
                test_command: Sequence[str] = ("python", "-m", "unittest", "discover", "-v"),
                runner: Optional[TestRunner] = None,
                behavior_change: bool = True, scan_security: bool = True) -> dict[str, Check]:
    """The evaluator's coded checks for a Python project, by name: for code_review_rubric() and as the
    catalog an on-the-fly rubric picks from (see rubric_design.py). Arguments as for code_review_rubric()."""
    baseline = Path(project)
    runner = _runner(sandbox, test_command, runner)
    checks: list[Check] = [PassingTests(baseline, runner), Complexity(baseline), Duplication(baseline)]
    if behavior_change:
        checks.append(FailToPass(baseline, runner))
    if scan_security:
        checks.append(SecurityScan(baseline))
    return {check.name: check for check in checks}


def _runner(sandbox: Optional[Sandbox], test_command: Sequence[str], runner: Optional[TestRunner]) -> TestRunner:
    if (sandbox is None) == (runner is None):
        raise ValueError("pass either sandbox (with test_command) or a ready TestRunner, not both or neither")
    return runner or TestRunner(test_command, sandbox=sandbox)


def text_checks(*, allowed_contacts: frozenset[str] = frozenset()) -> dict[str, Check]:
    """The evaluator's coded checks for written replies, by name (see code_checks)."""
    return {check.name: check for check in (Readability(), PiiExposure(allowed_contacts))}


def code_review_rubric(project: Path, judge: Model, *, sandbox: Optional[Sandbox] = None,
                       test_command: Sequence[str] = ("python", "-m", "unittest", "discover", "-v"),
                       runner: Optional[TestRunner] = None,
                       behavior_change: bool = True, scan_security: bool = True) -> Rubric:
    """Code checks first; the judge model only rates what code cannot, and must be independent of the
    doer's model. The doer's tests run as `test_command` inside `sandbox` (use ContainerSandbox for a
    real doer) and must report per-test results (unittest -v or pytest -v). Or pass a ready `runner`
    instead, e.g. with a scoped command or the project's own output parsers (see swe_bench.py).
    `behavior_change`: set False for refactors, where no new test should fail on the old code.
    `scan_security` needs Bandit."""
    baseline = Path(project)
    runner = _runner(sandbox, test_command, runner)
    catalog = code_checks(baseline, runner=runner, behavior_change=behavior_change, scan_security=scan_security)

    def coded(*names: str) -> tuple[Check, ...]:
        return tuple(catalog[name] for name in names if name in catalog)

    # One judge call rates every judged criterion, each issue under one criterion. The judge rates the
    # diff the evaluator computed, not the author's summary of it. A serious claim that the change is
    # incomplete or wrong must come with a test that fails on it, which the evaluator runs.
    panel = JudgePanel(judge, evidence=lambda artifact: code_diff(baseline, artifact),
                       prove=ProofByTest(baseline, runner))
    checks = {
        REPEAT_PR_RISK: (*coded("tests", "fail_to_pass"),
                         panel.check(REPEAT_PR_RISK, "Does the change completely and correctly implement the task, including edge "
                                "cases and error paths, so that no follow-up PR is needed? Do its tests really "
                                "verify the behavior, or are they tautological, over-mocked, or asserting what "
                                "the code under test computed itself?", provable=True)),
        REGRESSION_OR_VULNERABILITY: coded("tests", "bandit"),
        BIG_PICTURE: (panel.check(BIG_PICTURE, "Does the change account for the wider system (callers, data, operations, other "
                             "teams) and make its trade-offs explicit?"),),
        ENGINEERING_DEBT: (*coded("complexity"),
                           panel.check(ENGINEERING_DEBT, "Does the change add debt: hacks, TODOs, dead code, or new "
                                                         "behavior without tests?")),
        REUSE: (*coded("duplication"),
                panel.check(REUSE, "Does the change reuse or extend existing code, changing it where needed, "
                                   "rather than adding a parallel implementation or a shortcut?")),
        INDEPENDENT_QUALITY: (panel.check(INDEPENDENT_QUALITY, "Judged independently of the author's claims, how robust, scalable and "
                                     "maintainable is the change?"),),
        SIMPLICITY: (panel.check(SIMPLICITY, "Is this the simplest design that fully solves the task, without speculative "
                            "abstraction or scope creep?"),),
    }
    return Rubric("code review", tuple(replace(c, checks=checks.get(c, ())) for c in CODE_REVIEW_CRITERIA),
                  disclosure_criterion=BLIND_SPOTS.id, disclosure_check=JudgedDisclosure(judge))


# Who the doer is for code tasks: the bar it is held to, beyond the rubric's letter.
PRINCIPAL_ENGINEER = (
    "You are a principal software engineer. You own outcomes, not tickets: you understand the problem and the "
    "system around it before changing anything, weigh the alternatives and make the trade-offs explicit, and "
    "choose the simplest design that fully solves the problem. You extend and reuse what exists, changing it "
    "where it should change, rather than bolting on a parallel path. You prove behavior with tests that would "
    "fail without your change, and you leave the code easier to maintain than you found it. You know a "
    "principal's work is held to a higher bar than anyone's.")

CODE_TEAM: tuple[Role, ...] = (
    Role("security", "Find exploitable vulnerabilities: unsafe input handling, injection, authz gaps, secret exposure.",
         frozenset({REGRESSION_OR_VULNERABILITY.id})),
    Role("sre", "Assess failure modes, observability, scalability limits, rollout and rollback safety.",
         frozenset({INDEPENDENT_QUALITY.id})),
    Role("blind_spot", "Challenge assumptions; find unhandled scenarios, missing requirements, unweighed trade-offs.",
         frozenset({BLIND_SPOTS.id, BIG_PICTURE.id})),
    Role("regression", "Find behavior changes for existing callers and missing regression tests.",
         frozenset({REGRESSION_OR_VULNERABILITY.id, REPEAT_PR_RISK.id})),
    Role("qa", "Verify the change fully satisfies the task, including edge cases and error paths.",
         frozenset({REPEAT_PR_RISK.id, INDEPENDENT_QUALITY.id})),
    Role("maintainability", "Flag duplication, missed reuse/extension of existing code, shortcuts, and added debt.",
         frozenset({REUSE.id, ENGINEERING_DEBT.id})),
    Role("simplicity", "Flag unnecessary abstraction, indirection, or scope beyond the task.",
         frozenset({SIMPLICITY.id, ENGINEERING_DEBT.id})),
)

# Reviews a plan before any of it is coded (see planning.py): fewer perspectives than a code review,
# each judging whether delivering the plan as written would complete the work well.
PLAN_TEAM: tuple[Role, ...] = (
    Role("consistency", "Check the plan delivers the complete task: a definition of done that matches it, nothing "
                        "contradicting itself or the code, and per-PR verification that would show it is done.",
         frozenset({REPEAT_PR_RISK.id})),
    Role("threat_model", "Find what the planned change could break or expose: affected callers, untrusted input, "
                         "security boundaries, and whether the plan tests for them.",
         frozenset({REGRESSION_OR_VULNERABILITY.id})),
    Role("blind_spot", "Challenge the plan's assumptions; find unhandled scenarios and missing requirements.",
         frozenset({BLIND_SPOTS.id})),
    Role("big_picture", "Judge the approach: trade-offs, reuse or extension of existing code over new code, the "
                        "simplest design that works, and the debt it would add.",
         frozenset({BIG_PICTURE.id, REUSE.id, SIMPLICITY.id, ENGINEERING_DEBT.id})),
)


# Customer support: a non-coding rubric built on standard contact-center quality measures.
def support_rubric(judge: Model, *, allowed_contacts: frozenset[str] = frozenset()) -> Rubric:
    coded = text_checks(allowed_contacts=allowed_contacts)
    panel = JudgePanel(judge)
    resolution = Criterion("first_contact_resolution", "Resolves the issue without the customer having to contact "
                                                       "us again")
    compliance = Criterion("compliance", "Privacy or policy violations", False)
    return Rubric("customer support reply", (
        replace(resolution, checks=(panel.check(resolution, "Would this reply fully resolve the customer's issue, so "
                                                            "they do not need to contact support again?"),)),
        replace(compliance, checks=(coded["pii"], panel.check(compliance, "Does the reply break policy, promise what "
                                                                          "policy does not allow, or share information "
                                                                          "it should not?"))),
        Criterion("readability", "Clear, plain language", checks=(coded["flesch"],)),
        Criterion("disclosure", "Limits, escalations and uncertainties disclosed"),
    ), disclosure_criterion="disclosure", disclosure_check=JudgedDisclosure(judge))


SUPPORT_TEAM: tuple[Role, ...] = (
    Role("resolution", "Check that the reply answers the actual problem and every question asked.",
         frozenset({"first_contact_resolution"})),
    Role("compliance", "Check privacy, refund and security policy; no personal data, no unauthorized promises.",
         frozenset({"compliance"})),
    Role("editor", "Make the reply short, plain and kind.", frozenset({"readability"})),
    Role("qa", "Find what the reply leaves unsaid: limits, next steps, escalations.",
         frozenset({"disclosure", "first_contact_resolution"})),
)
