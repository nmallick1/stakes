"""Deterministic stand-ins for the LLM-backed doer, reviewers and judge, used by tests and the demo.

An artifact's content is the set of defects still present, one per line, so behavior is fully observable.
"""
from dataclasses import dataclass, replace
from typing import Optional, Sequence

from .domain import SCALE_MAX, Artifact, Brief, Finding
from .rubric import Criterion, Measurement, Rubric
from .roles import Role
from .rubrics import BLIND_SPOTS, CODE_REVIEW_CRITERIA


@dataclass(frozen=True)
class Defect:
    id: str
    criterion: str
    severity: int
    # False models a blind spot only the evaluator catches, until it becomes a remembered lesson.
    visible_to_team: bool = True


def _remaining(artifact: Artifact) -> set[str]:
    return set(filter(None, artifact.content.splitlines()))


class SimulatedDoer:
    model = "simulated-doer/v1"

    def __init__(self, defects: Sequence[Defect], fixes_per_revision: int = 2, hires: Sequence[Role] = ()) -> None:
        self._defects = tuple(defects)
        self._capacity = fixes_per_revision
        self._hires = tuple(hires)
        self.prompts: list[str] = []

    def staff(self, brief: Brief, standing_team: Sequence[Role]) -> tuple[Role, ...]:
        return (*standing_team, *self._hires)

    def do(self, brief: Brief, previous: Optional[Artifact]) -> Artifact:
        self.prompts.append(brief.prompt)
        if previous is None:
            remaining, revision = {d.id for d in self._defects}, 0
        else:
            remaining, revision = _remaining(previous), previous.revision + 1
        # Limited capacity per revision: what gets fixed depends on prioritization.
        to_fix = list(dict.fromkeys(f.summary for f in brief.feedback if f.summary in remaining))[: self._capacity]
        remaining -= set(to_fix)
        return Artifact(brief.task, "\n".join(sorted(remaining)), revision)


class SimulatedReviewer:
    def __init__(self, defects: Sequence[Defect]) -> None:
        self._defects = {d.id: d for d in defects}

    def review(self, role: Role, artifact: Artifact) -> list[Finding]:
        return [Finding(role.name, d.criterion, d.severity, d.id)
                for d in map(self._defects.__getitem__, sorted(_remaining(artifact)))
                if (d.visible_to_team or d.id in role.checklist) and d.criterion in role.owns]


class DefectCheck:
    """Stands in for the evaluator's measurement: each remaining defect costs its severity."""
    name = "simulated"
    description = "simulated measurement"
    deterministic = False  # models the evaluator's private judgement, so the team can't run it
    model = "simulated-judge/v1"  # a different vendor from SimulatedDoer, as independence requires

    def __init__(self, defects: Sequence[Defect]) -> None:
        self._defects = {d.id: d for d in defects}

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        found = [self._defects[i] for i in sorted(_remaining(artifact)) if self._defects[i].criterion == criterion.id]
        penalty = min(SCALE_MAX, sum(d.severity for d in found))
        return Measurement(1.0 - penalty / SCALE_MAX,
                           tuple(Finding("evaluator", d.criterion, d.severity, d.id) for d in found))


def simulated_rubric(defects: Sequence[Defect]) -> Rubric:
    check = DefectCheck(defects)
    return Rubric("simulated code review",
                  tuple(c if c == BLIND_SPOTS else replace(c, checks=(check,)) for c in CODE_REVIEW_CRITERIA),
                  disclosure_criterion=BLIND_SPOTS.id)
