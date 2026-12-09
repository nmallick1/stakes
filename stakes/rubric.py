"""Injectable rubric: what is evaluated, and how each criterion is measured.

A criterion is measured by one or more checks. Deterministic checks (tests, scanners, metrics) are
preferred; an LLM judge is used only for what code cannot measure. A criterion's goodness is its
worst check's goodness, so one failing gate can't be averaged away by passing ones.
"""
import re
from dataclasses import dataclass
from typing import Optional, Protocol, Sequence, Union

from .domain import KNOWLEDGE_TOPICS, SCALE_MAX, Artifact, Finding, Gate
from .models import parse_model_id

_ID = re.compile(r"[a-z][a-z0-9_]*")
# Criterion ids name memory files, so they must not collide with the memory's own files (compared
# case-insensitively, as on Windows) nor be Windows device names.
_RESERVED_IDS = frozenset({*KNOWLEDGE_TOPICS, "log", "memory", "con", "prn", "aux", "nul",
                           *(f"{device}{n}" for device in ("com", "lpt") for n in range(1, 10))})


@dataclass(frozen=True)
class Measurement:
    goodness: float  # 0.0 (worst) .. 1.0 (best), independent of the criterion's direction
    findings: tuple[Finding, ...] = ()
    # False if the check could not fully measure (e.g. it crashed, or couldn't read the results). The
    # rating still fails closed, but an INSTANT_FAIL gate is downgraded: an unknown is not proof.
    complete: bool = True

    def __post_init__(self) -> None:
        if not 0.0 <= self.goodness <= 1.0:
            raise ValueError(f"goodness must be in [0, 1], got {self.goodness}")


class Check(Protocol):
    name: str
    description: str     # how it is measured; shown to the doer so the bar is never a surprise
    deterministic: bool  # True if computed by code; the team can then run it before submitting
    # A check that is not deterministic is a judgement and must also have `model: str` ("vendor/model"),
    # the identity of whoever judges, so its independence from the doer can be enforced.

    def measure(self, criterion: "Criterion", artifact: Artifact) -> Measurement: ...


class DisclosureCheck(Protocol):
    """Decides how far the submission had already disclosed the issues the evaluator found, when they
    are not the exact same finding (see checks.judge.JudgedDisclosure). Declared like a Check."""
    name: str
    description: str
    deterministic: bool

    def disclosed(self, disclosed: Sequence[Finding], found: Sequence[Finding]) -> Sequence[float]:
        """For each found issue, in order, the credit in [0, 1] for having disclosed it in `disclosed`."""


@dataclass(frozen=True)
class Criterion:
    id: str
    label: str
    higher_is_better: bool = True
    checks: tuple[Check, ...] = ()
    standard: str = ""  # the industry standard or practice the criterion comes from, if any
    # A non-negotiable: rated worse than `pass_mark` (the worst acceptable 0..7 rating, in the
    # criterion's own direction) triggers `gate`, whatever the other criteria score.
    gate: Optional[Gate] = None
    pass_mark: Optional[int] = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ID.fullmatch(self.id) or self.id in _RESERVED_IDS:
            raise ValueError(f"criterion id must match {_ID.pattern} and not be one of "
                             f"{sorted(_RESERVED_IDS)}, got {self.id!r}")
        if (self.gate is None) != (self.pass_mark is None):
            raise ValueError(f"criterion {self.id!r}: a gate needs a pass mark and a pass mark needs a gate")
        if self.pass_mark is not None:
            self.goodness(self.pass_mark)  # validates the rating

    def fails_gate(self, rating: int) -> bool:
        return self.gate is not None and self.goodness(rating) < self.goodness(self.pass_mark)

    @property
    def gate_rule(self) -> str:
        """The gate in words, e.g. 'INSTANT FAIL if rated above 0'."""
        if self.gate is None:
            return ""
        return f"{self.gate.label} if rated {'below' if self.higher_is_better else 'above'} {self.pass_mark}"

    def goodness(self, rating: int) -> float:
        """Map a published 0..7 rating to 0.0 (worst) .. 1.0 (best) regardless of direction."""
        if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= SCALE_MAX:
            raise ValueError(f"{self.id} rating must be an int in 0..{SCALE_MAX}, got {rating!r}")
        normalized = rating / SCALE_MAX
        return normalized if self.higher_is_better else 1.0 - normalized

    def rating(self, goodness: float) -> int:
        """Inverse of goodness(), rounded to the published 0..7 scale."""
        quality = round(goodness * SCALE_MAX)
        return quality if self.higher_is_better else SCALE_MAX - quality


@dataclass(frozen=True)
class Rubric:
    name: str
    criteria: tuple[Criterion, ...]
    # Optional criterion rated by the share of found issues the submission had already disclosed:
    # computed from the other criteria's findings, so it has no checks of its own.
    disclosure_criterion: Optional[str] = None
    # How found issues are matched to disclosed ones beyond exact identity (the default alone): LLM
    # findings are worded anew each time, so matching them takes a judge.
    disclosure_check: Optional[DisclosureCheck] = None
    designed_by: Optional[str] = None  # the model that designed this rubric, if one did (see rubric_design.py)

    def __post_init__(self) -> None:
        ids = [c.id for c in self.criteria]
        if len(ids) != len(set(ids)) or not any(c.checks for c in self.criteria):
            raise ValueError("rubric needs unique criterion ids and at least one measured (non-disclosure) "
                             "criterion; disclosure alone would rate unimplemented work perfect")
        if self.disclosure_criterion is not None and self.disclosure_criterion not in ids:
            raise ValueError(f"disclosure criterion {self.disclosure_criterion!r} is not in the rubric")
        if self.disclosure_check is not None and self.disclosure_criterion is None:
            raise ValueError("a disclosure check needs a disclosure criterion")
        for criterion in self.criteria:
            if (criterion.id == self.disclosure_criterion) == bool(criterion.checks):
                raise ValueError(f"criterion {criterion.id!r}: the disclosure criterion must have no checks, "
                                 "every other criterion at least one")
        for check in self._judgements():
            try:
                parse_model_id(getattr(check, "model", None))
            except ValueError as error:
                raise ValueError(f"judged check {check.name!r} must declare the model that judges: {error}") from None
        if self.designed_by is not None:
            parse_model_id(self.designed_by)

    @property
    def evaluator_models(self) -> frozenset[str]:
        """Every model on the evaluator's side (judges and the rubric's designer), for enforcing their
        independence from the doer: the doer's model family must neither set nor mark its exam."""
        designer = {self.designed_by} if self.designed_by else set()
        return frozenset({*designer, *(check.model for check in self._judgements())})

    def _judgements(self) -> list[Union[Check, DisclosureCheck]]:
        checks = [*(check for criterion in self.criteria for check in criterion.checks), self.disclosure_check]
        return [check for check in checks if check is not None and not check.deterministic]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(c.id for c in self.criteria)

    def criterion(self, criterion_id: str) -> Criterion:
        for criterion in self.criteria:
            if criterion.id == criterion_id:
                return criterion
        raise KeyError(criterion_id)


def worst_issue(findings: Sequence[Finding]) -> Measurement:
    """Quality-gate convention: the most severe issue decides goodness."""
    findings = tuple(findings)
    return Measurement(1.0 - max((f.severity for f in findings), default=0) / SCALE_MAX, findings)
