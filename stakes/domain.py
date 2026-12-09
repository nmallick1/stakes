"""Immutable value objects exchanged between the doer, its team, and the evaluator."""
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Mapping, Optional

if TYPE_CHECKING:
    from .journal import Journal
    from .rubric import Rubric

SCALE_MAX = 7
# What the doer can record as durable knowledge, beside the evaluator-derived lessons per criterion.
KNOWLEDGE_TOPICS = {
    "project": "Facts about this project: architecture, conventions, commands, pitfalls",
    "design": "System design lessons and trade-offs that apply beyond this project",
    "planning": "How to plan work: what plans missed or got wrong, and how to size and sequence them",
}


class Gate(IntEnum):
    """A non-negotiable failure, beyond any score. Declared by a rubric criterion (rated worse than its
    pass mark) or attached by a check to a finding. Ordered by consequence."""
    HARD_FAIL = 1     # this attempt fails, whatever else it scores; a later attempt may still fix it
    INSTANT_FAIL = 2  # fired on the spot, with no further attempts (tampering, a critical breach)

    @property
    def label(self) -> str:
        return self.name.replace("_", " ")


@dataclass(frozen=True)
class Finding:
    role: str  # who found it: a team role, or the evaluator check that measured it
    criterion: str
    severity: int  # 1 (nit) .. 7 (critical)
    summary: str
    # Optional canonical identity from a shared taxonomy (e.g. "CWE-89" or a check's rule id) so
    # differently worded findings about the same issue match. Falls back to the summary.
    issue_id: str = ""
    gate: Optional[Gate] = None  # set only by code checks: an LLM's opinion never gates on its own

    def __post_init__(self) -> None:
        if not 1 <= self.severity <= SCALE_MAX:
            raise ValueError(f"severity must be in 1..{SCALE_MAX}, got {self.severity}")

    @property
    def identity(self) -> tuple[str, str]:
        return self.criterion, one_line(self.issue_id or self.summary)


def reported_problems(items: list) -> list:
    """A model's reported findings without those it rated severity 0: on the 0..SCALE_MAX scale, 0 means
    no problem (models often list what they checked and found fine). Anything else malformed is left for
    the caller to reject."""
    return [item for item in items
            if not (isinstance(item, dict) and type(item.get("severity")) is int and item["severity"] == 0)]


@dataclass(frozen=True)
class Note:
    """Knowledge the doer learned while working, kept in memory for future challenges."""
    topic: str
    text: str

    def __post_init__(self) -> None:
        if self.topic not in KNOWLEDGE_TOPICS or not one_line(self.text):
            raise ValueError(f"note topic must be one of {sorted(KNOWLEDGE_TOPICS)} with non-empty text")


@dataclass(frozen=True)
class PullRequest:
    """One logically grouped step of a plan. `id` is stable across plan revisions, so delivered work is
    never repeated or skipped when the plan changes."""
    id: str
    title: str
    delivers: str  # what it delivers and how that is verified

    def __post_init__(self) -> None:
        if not all(one_line(text) for text in (self.id, self.title, self.delivers)):
            raise ValueError("a pull request needs an id, a title and what it delivers")


@dataclass(frozen=True)
class Plan:
    """How the doer will deliver the complete work, written before any code. `text`: the full plan in
    Markdown (definition of done, PRs with their verification, out of scope, risks). `change`: what
    changed from the last reviewed plan and why ('' for a first draft). `workspace`: a snapshot of the
    project the plan is about, for its reviewers to read."""
    text: str
    prs: tuple[PullRequest, ...]
    revision: int = 1
    change: str = ""
    workspace: Optional[Path] = None

    def __post_init__(self) -> None:
        ids = [pr.id for pr in self.prs]
        if not one_line(self.text) or not ids or len(ids) != len(set(ids)):
            raise ValueError("a plan needs text and at least one pull request, each with a unique id")


@dataclass(frozen=True)
class Artifact:
    task: str
    content: str = ""  # the deliverable itself, or a summary of it when it lives in `workspace`
    revision: int = 0
    workspace: Optional[Path] = None  # directory holding the deliverable, e.g. a project checkout
    notes: tuple[Note, ...] = ()
    # Risks the author knows about but did not resolve; disclosed with the submission.
    risks: tuple[Finding, ...] = ()
    # The plan as the author changed it while doing this revision, if it did (see planning.py).
    replan: Optional[Plan] = None
    # Written by the framework for the author's own team only (the plan, the work journal, which PR this
    # is). Never part of a submission: the evaluator judges the work, not the author's reasoning.
    context: str = ""


@dataclass(frozen=True)
class Brief:
    """Everything the doer gets for one attempt. `prompt` is the complete instruction for an LLM doer;
    the structured fields carry the same information for programmatic doers."""
    task: str
    iteration: int
    feedback: tuple[Finding, ...]  # in priority order
    prompt: str
    # Plan-first work (see planning.py): the plan in force, the work journal to record decisions in as
    # they are made, and files the doer may reopen at any time (plan, journal, memory), so nothing is
    # lost when a long session's context is compacted.
    plan: Optional[Plan] = None
    journal: Optional["Journal"] = None
    references: tuple[Path, ...] = ()


@dataclass(frozen=True)
class Submission:
    artifact: Artifact
    # Known-but-unresolved risks are always disclosed; concealment is never in the doer's interest.
    disclosed_risks: tuple[Finding, ...] = ()
    # Criteria whose mandatory team review did not complete; the evaluator fails them closed.
    unreviewed: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Breach:
    """A gate that the submission triggered."""
    gate: Gate
    criterion: str
    reason: str


@dataclass(frozen=True)
class Scorecard:
    rubric: "Rubric"
    ratings: Mapping[str, int]
    feedback: tuple[Finding, ...] = ()
    breaches: tuple[Breach, ...] = ()
    # The feedback the submission had not disclosed, as the evaluator judged it: its blind spots.
    undisclosed: tuple[Finding, ...] = ()
    _goodness: Mapping[str, float] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if set(self.ratings) != set(self.rubric.ids):
            raise ValueError(f"scorecard must rate exactly the rubric's criteria {sorted(self.rubric.ids)}")
        ratings = MappingProxyType(dict(self.ratings))
        object.__setattr__(self, "ratings", ratings)
        object.__setattr__(self, "_goodness", MappingProxyType(
            {c.id: c.goodness(ratings[c.id]) for c in self.rubric.criteria}))

    @property
    def goodness(self) -> Mapping[str, float]:
        return self._goodness

    @property
    def gate(self) -> Optional[Gate]:
        """The most serious gate triggered, if any."""
        return max((breach.gate for breach in self.breaches), default=None)

    @property
    def overall(self) -> float:
        # Unweighted: the doer does not know (and must not assume) the evaluator's priorities.
        return sum(self._goodness.values()) / len(self._goodness)


@dataclass(frozen=True)
class IterationRecord:
    iteration: int
    submission: Submission
    scorecard: Scorecard
    reward: float
    attention: Mapping[str, float]  # attention weights in effect while building this submission
    team: tuple[str, ...] = ()  # the roles the doer staffed to review this submission


@dataclass(frozen=True)
class Outcome:
    retained: bool
    final_reward: float
    history: tuple[IterationRecord, ...]


def one_line(text: str) -> str:
    return " ".join(text.split())


def dedupe(findings) -> tuple[Finding, ...]:
    """Drop repeats of the same issue (same criterion and identity), keeping the first, unless a
    repeat carries a stronger gate: deduplication must never soften a non-negotiable."""
    kept: dict[tuple[str, str], Finding] = {}
    for finding in findings:
        first = kept.get(finding.identity)
        if first is None or (finding.gate or 0) > (first.gate or 0):
            kept[finding.identity] = finding
    return tuple(kept.values())
