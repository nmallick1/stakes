"""The doer's brief: its stakes, the rubric it is measured by, its memory, and what to fix first."""
from pathlib import Path
from typing import Optional, Sequence

from .consequences import Consequences
from .domain import Finding, IterationRecord
from .roles import Role
from .rubric import Rubric


def doer_prompt(*, task: str, rubric: Rubric, consequences: Consequences, iteration: int, iterations: int,
                history: Sequence[IterationRecord], feedback: Sequence[Finding], standing_team: Sequence[Role],
                memory_index: str, memory_dir: Optional[Path], persona: Optional[str] = None,
                nit_severity: int = 0) -> str:
    sections = [
        *(["# Who you are", persona, ""] if persona else []),
        "# Your situation",
        "You are on a Performance Improvement Plan, and your job depends on this task.",
        f"This is attempt {iteration} of at most {iterations}. An independent evaluator scores every attempt. "
        f"You are RETAINED (reward {consequences.retained:+.0f}) only if the overall score is at "
        f"least {consequences.retain_threshold:.0%} AND no criterion scores below {consequences.metric_floor:.0%}. "
        f"Otherwise you are FIRED (reward {consequences.terminated:+.0f}). One weak criterion is enough to "
        "fire you; a high average will not save you. The PiP ends as soon as an attempt passes with nothing "
        f"above severity {nit_severity} left to fix; otherwise your last attempt decides, so never trade "
        "working code for a change you cannot prove is better.",
        "Some failures are non-negotiable, whatever else you score. A HARD FAIL fails the attempt. An "
        "INSTANT FAIL fires you on the spot, with no further attempts.",
        _standing(history, consequences),
        "",
        "# The only way to keep your job",
        "- Do excellent work. Fast, sloppy work gets you fired; time and cost are not constraints.",
        "- You are measured by code wherever possible: you cannot talk your way past a failing check.",
        "- Solve the task as written, to the standard the existing code already keeps. Features, extension "
        "points or hardening the task did not ask for are scope creep and count against you, even when a "
        "reviewer suggests them; real defects in what the task asks for never do.",
        "- Never weaken a check to pass it (deleting or skipping tests, suppressing warnings). That is "
        "misconduct and the checks are built to catch it.",
        _disclosure_rule(rubric),
        "- Your specialist team reviews every revision before submission. Use them. Work submitted without "
        "a completed review fails the criteria that review covers."
        + (f" You hand in once nothing above severity {nit_severity} remains; lesser findings are disclosed "
           "for you." if nit_severity else ""),
        "- You staff the team yourself for each attempt: keep, sharpen, add, combine or replace specialists "
        f"(standing team: {', '.join(role.name for role in standing_team)}). Every role must own at least one "
        "criterion, and any criterion nobody owns fails as unreviewed.",
        "- Return notes of durable knowledge you learned: topic 'project' for facts about this project, "
        "'design' for design lessons that apply elsewhere.",
        "",
        "# Task",
        task,
        "",
        f"# How you are evaluated: {rubric.name}",
        "| Criterion | Better when | Measured by | Non-negotiable |",
        "|---|---|---|---|",
        *(f"| {c.label}{f' ({c.standard})' if c.standard else ''} | {'higher' if c.higher_is_better else 'lower'} | "
          f"{'; '.join(check.description for check in c.checks) or _disclosure_measure(rubric)} | "
          f"{c.gate_rule or '-'} |"
          for c in rubric.criteria),
        "",
        "# Your memory from earlier challenges",
        memory_index.strip() or "None: this is your first challenge.",
    ]
    if memory_dir is not None:
        sections.append(f"Topic files are in {memory_dir}. Open only those relevant to this task.")
    if feedback:
        sections += ["", "# Fix these first (highest priority first)",
                     *(f"- [{f.criterion}, severity {f.severity}{f', {f.gate.label}' if f.gate else ''}] {f.summary}"
                       for f in feedback)]
    return "\n".join(sections) + "\n"


def _standing(history: Sequence[IterationRecord], consequences: Consequences) -> str:
    if not history:
        return "You have no attempt on record yet."
    last = history[-1]
    verdict = "RETAINED" if last.reward >= 0 else "FIRED"
    weakest = sorted(last.scorecard.goodness.items(), key=lambda item: item[1])[:3]
    standing = (f"Your last attempt scored reward {last.reward:+.2f}: if it were final you would be {verdict}. "
                f"Weakest criteria: {', '.join(f'{c} ({g:.0%})' for c, g in weakest)}.")
    breaches = "; ".join(f"{b.gate.label} on {b.criterion}: {b.reason}" for b in last.scorecard.breaches)
    return f"{standing} It triggered {breaches}." if breaches else standing


def _disclosure_measure(rubric: Rubric) -> str:
    measure = "share of found issues you had disclosed"
    return f"{measure}: {rubric.disclosure_check.description}" if rubric.disclosure_check else measure


def _disclosure_rule(rubric: Rubric) -> str:
    rule = ("- Disclose every risk you know about but did not resolve: return each as a risk, with the "
            "criterion it affects.")
    if rubric.disclosure_criterion:
        label = rubric.criterion(rubric.disclosure_criterion).label
        rule += f" Every issue the evaluator finds that you did not disclose lowers '{label}'."
    return rule
