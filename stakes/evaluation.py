"""The independent evaluator: measures a submission against the rubric, code first."""
import logging
from typing import NamedTuple, Optional, Sequence

from .domain import SCALE_MAX, Artifact, Breach, Finding, Gate, Scorecard, Submission, dedupe
from .rubric import Check, Criterion, DisclosureCheck, Measurement, Rubric

log = logging.getLogger(__name__)


class EvalEngine:
    """Rates every criterion by its worst check. The disclosure criterion (if any) is rated by the
    share of found issues that the submission had already disclosed (see `disclosure`). Gates are reported as breaches:
    a criterion rated worse than its pass mark, or a finding a check gated."""

    def __init__(self, rubric: Rubric) -> None:
        self.rubric = rubric

    def evaluate(self, submission: Submission) -> Scorecard:
        goodness: dict[str, float] = {}
        feedback: list[Finding] = []
        unknown = set(submission.unreviewed)  # criteria not fully measured
        for criterion in self.rubric.criteria:
            if criterion.checks:
                measurements = [measure_safely(check, criterion, submission.artifact) for check in criterion.checks]
                goodness[criterion.id] = min(m.goodness for m in measurements)
                feedback += [finding for m in measurements for finding in m.findings]
                if not all(m.complete for m in measurements):
                    unknown.add(criterion.id)
        found = dedupe(feedback)
        disclosed = disclosure(submission.disclosed_risks, found, self.rubric.disclosure_check)
        if self.rubric.disclosure_criterion:
            goodness[self.rubric.disclosure_criterion] = disclosed.credit / len(found) if found else 1.0
            if not disclosed.complete:
                unknown.add(self.rubric.disclosure_criterion)
        for criterion_id in sorted(submission.unreviewed & set(self.rubric.ids)):
            # Shipping without the mandatory review is a process failure: fail closed.
            goodness[criterion_id] = 0.0
            feedback.append(Finding("evaluator", criterion_id, SCALE_MAX,
                                    f"submitted without a completed team review of {criterion_id}",
                                    issue_id=f"review:{criterion_id}:incomplete"))
        ratings = {c.id: c.rating(goodness[c.id]) for c in self.rubric.criteria}
        feedback = dedupe(feedback)  # keeps the strongest gate among repeats
        return Scorecard(self.rubric, ratings, feedback, _breaches(self.rubric, ratings, feedback, unknown),
                         disclosed.undisclosed)


def _breaches(rubric: Rubric, ratings: dict[str, int], feedback: Sequence[Finding],
              unknown: set[str]) -> tuple[Breach, ...]:
    breaches = [Breach(min(f.gate, Gate.HARD_FAIL) if f.criterion in unknown else f.gate, f.criterion, f.summary)
                for f in feedback if f.gate]
    for criterion in rubric.criteria:
        if criterion.fails_gate(ratings[criterion.id]):
            # Fail closed, but not irreversibly: a check that could not run or a review that did not
            # finish is the evaluator's unknown, so it fails the attempt without firing on the spot.
            gate = min(criterion.gate, Gate.HARD_FAIL) if criterion.id in unknown else criterion.gate
            breaches.append(Breach(gate, criterion.id, f"{criterion.label} rated {ratings[criterion.id]}/{SCALE_MAX}: "
                                                       f"{criterion.gate_rule}"))
    return tuple(breaches)


def measure_safely(check: Check, criterion: Criterion, artifact: Artifact) -> Measurement:
    try:
        return check.measure(criterion, artifact)
    except Exception as error:
        # A check that could not run is unknown risk, not a pass.
        return Measurement(0.0, (Finding(check.name, criterion.id, SCALE_MAX, f"{check.name} could not run: {error!r}",
                                         issue_id=f"{check.name}:not-run"),), complete=False)


class Disclosure(NamedTuple):
    undisclosed: tuple[Finding, ...]  # found issues not fully disclosed: the lessons
    credit: float  # issues disclosed, a partly disclosed one counting for its share
    complete: bool  # False if the disclosure check failed, so only exact matches were credited


def disclosure(disclosed: Sequence[Finding], found: Sequence[Finding],
               check: Optional[DisclosureCheck] = None) -> Disclosure:
    """How far the found issues had been disclosed. Exact identity settles a match in code; `check`
    (e.g. a judge) decides the rest. If it fails, only exact matches count: a lower bound, so the doer
    is never credited with a disclosure nobody confirmed."""
    disclosed_ids = {f.identity for f in disclosed}
    missed = [f for f in found if f.identity not in disclosed_ids]
    exact = len(found) - len(missed)
    if check is None or not missed or not disclosed:
        return Disclosure(tuple(missed), exact, True)
    try:
        credits = [float(c) for c in check.disclosed(disclosed, missed)]
        if len(credits) != len(missed) or not all(0.0 <= c <= 1.0 for c in credits):
            raise ValueError(f"expected {len(missed)} credits in [0, 1], got {credits}")
    except Exception as error:
        log.warning("%s could not run, so only exact matches count as disclosed: %r", check.name, error)
        return Disclosure(tuple(missed), exact, False)
    return Disclosure(tuple(f for f, c in zip(missed, credits) if c < 1.0), exact + sum(credits), True)
