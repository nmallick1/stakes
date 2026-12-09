"""The PiP agent: the doer builds -> its team reviews -> it revises -> it submits -> the independent
evaluator scores -> it learns. Repeated for up to N iterations, until an attempt passes with nothing
left to fix; the final score decides retained or fired."""
from pathlib import Path
from typing import Callable, Optional, Protocol, Sequence, Union

from .consequences import Consequences
from .domain import (SCALE_MAX, Artifact, Brief, Finding, Gate, IterationRecord, Note, Outcome, Scorecard, Submission,
                     dedupe)
from .learning import AttentionLearner
from .memory import Memory
from .models import ensure_independent
from .prompts import doer_prompt
from .roles import Role, uncovered, validate_roles, validate_team
from .rubric import Rubric
from .team import Review, Reviewer, blocking, convene


class Doer(Protocol):
    """The primary role that does the work (e.g. an LLM coding agent working in a copy of the project)."""
    model: str  # "vendor/model"; the evaluator's judges must be independent of it

    def staff(self, brief: Brief, standing_team: Sequence[Role]) -> Sequence[Role]:
        """Assemble the review team for this attempt: keep, sharpen, add, combine or drop specialists.
        Any criterion the team leaves unowned goes unreviewed, and the evaluator fails it."""

    def do(self, brief: Brief, previous: Optional[Artifact]) -> Artifact: ...


class Evaluator(Protocol):
    """Independent judge. The doer is told the rubric but never scores itself."""
    rubric: Rubric

    def evaluate(self, submission: Submission) -> Scorecard: ...


class PipAgent:
    def __init__(
        self,
        doer: Doer,
        reviewer: Reviewer,
        evaluator: Evaluator,
        team: Sequence[Role],
        *,
        consequences: Consequences = Consequences(),
        iterations: int = 3,
        max_revisions: int = 5,
        nit_severity: int = 2,
        review_timeout_s: Optional[float] = 600.0,
        memory_dir: Optional[Union[str, Path]] = None,
        judge_independence: str = "vendor",
        persona: Optional[str] = None,
        project: Optional[str] = None,
    ) -> None:
        """`team`: the standing team, which must cover the rubric; the doer staffs each attempt from it.
        `memory_dir`: where knowledge and lessons accumulate across challenges (see memory.py).
        Without it, every challenge starts from a blank slate.
        `project`: a stable key for the project (e.g. 'django/django'): facts learned about it are kept
        apart from other projects' and recalled only when working on it again.
        `nit_severity`: team findings at or below this severity are disclosed with the submission but
        do not trigger another revision (0: revise until the team finds nothing).
        `persona`: who the doer is (e.g. rubrics.PRINCIPAL_ENGINEER), stated at the top of its brief.
        `judge_independence`: every judge must differ from the doer's model at this level, 'vendor'
        (default) or 'model'. Refuses to start otherwise."""
        validate_team(team, evaluator.rubric)
        ensure_independent(doer.model, evaluator.rubric.evaluator_models, judge_independence)
        if iterations < 1 or max_revisions < 0 or not 0 <= nit_severity < SCALE_MAX:
            raise ValueError(f"iterations must be >= 1, max_revisions >= 0 and nit_severity in 0..{SCALE_MAX - 1}")
        self._doer = doer
        self._reviewer = reviewer
        self._evaluator = evaluator
        self._rubric = evaluator.rubric
        self._team = tuple(team)
        self._consequences = consequences
        self._iterations = iterations
        self._max_revisions = max_revisions
        self._nit_severity = nit_severity
        self._review_timeout_s = review_timeout_s
        self._memory_dir = Path(memory_dir) if memory_dir else None
        self._persona = persona
        self._project = project

    def run(self, task: str) -> Outcome:
        # Load at run time, not construction, so lessons from any earlier challenge are picked up.
        memory = Memory.load(self._memory_dir, self._project) if self._memory_dir else Memory(self._project)
        memory_index = memory.index_markdown(self._rubric, self._team)
        learner = AttentionLearner(self._rubric.ids)

        history: list[IterationRecord] = []
        for iteration in range(1, self._iterations + 1):
            # Build on the best submission so far so a bad iteration never ratchets quality down,
            # but keep the latest evaluator feedback too: newly found issues may affect the baseline.
            best = max(history, key=lambda r: r.reward, default=None)
            previous = best.submission.artifact if best else None
            feedback = dedupe([*best.scorecard.feedback, *history[-1].scorecard.feedback]) if best else ()

            def brief(findings: Sequence[Finding], iteration: int = iteration) -> Brief:
                ordered = learner.prioritize(findings)
                return Brief(task, iteration, ordered, doer_prompt(
                    task=task, rubric=self._rubric, consequences=self._consequences, iteration=iteration,
                    iterations=self._iterations, history=history, feedback=ordered, standing_team=self._team,
                    memory_index=memory_index, memory_dir=self._memory_dir, persona=self._persona,
                    nit_severity=self._nit_severity),
                    references=(self._memory_dir,) if self._memory_dir else ())

            attention = learner.weights
            submission, team = self._attempt(brief, feedback, previous, memory)
            scorecard = self._evaluator.evaluate(submission)
            history.append(IterationRecord(iteration, submission, scorecard, self._consequences.reward(scorecard),
                                           attention, tuple(role.name for role in team)))
            learner.update(scorecard)
            if scorecard.gate is Gate.INSTANT_FAIL:
                break  # fired on the spot: no further attempts
            if self._consequences.is_retained(scorecard) and not blocking(scorecard.feedback, self._nit_severity):
                break  # off the PiP: reworking passing work only risks breaking it

        final = history[-1].scorecard
        outcome = Outcome(self._consequences.is_retained(final), self._consequences.final_reward(final),
                          tuple(history))
        if self._memory_dir:
            Memory.commit(self._memory_dir, self._rubric, self._team, task, outcome, project=self._project,
                          notes=self._reflect(task, outcome))
        return outcome

    def _attempt(self, brief: Callable[[Sequence[Finding]], Brief], evaluator_feedback: Sequence[Finding],
                 previous: Optional[Artifact], memory: Memory) -> tuple[Submission, tuple[Role, ...]]:
        """One attempt, up to the submission, and the team that reviewed it."""
        team = self._staff(brief(evaluator_feedback), memory)
        return self._build(brief, evaluator_feedback, previous, team), team

    def _reflect(self, task: str, outcome: Outcome) -> tuple[Note, ...]:
        """Knowledge to remember beyond what the submissions noted; none by default."""
        return ()

    def _staff(self, brief: Brief, memory: Memory) -> tuple[Role, ...]:
        """The doer's team for this attempt, each role briefed with the lessons for what it owns."""
        team = tuple(self._doer.staff(brief, self._team))
        validate_roles(team, self._rubric)
        return memory.brief(team)

    def _build(self, brief: Callable[[Sequence[Finding]], Brief], evaluator_feedback: Sequence[Finding],
               previous: Optional[Artifact], team: Sequence[Role]) -> Submission:
        artifact = self._doer.do(brief(evaluator_feedback), previous)
        review = self._review(team, artifact)
        for _ in range(self._max_revisions):
            blocking = review.blocking(self._nit_severity)
            if not blocking and not review.unreviewed:
                break
            if blocking:
                artifact = self._doer.do(brief([*evaluator_feedback, *blocking]), artifact)
            # An incomplete review is re-run (even with nothing to revise) before giving up on it.
            review = self._review(team, artifact)
        # Only the evaluator can confirm its own findings are resolved, so they stay disclosed until it
        # does. The doer's own known risks are disclosed beside everything its team found, nits included. Criteria the doer's
        # team left unowned were never reviewed, which fails them like an incomplete review.
        return Submission(artifact, dedupe([*evaluator_feedback, *review.findings, *artifact.risks]),
                          review.unreviewed | uncovered(team, self._rubric))

    def _review(self, team: Sequence[Role], artifact: Artifact) -> Review:
        return convene(team, self._reviewer, artifact, self._review_timeout_s)


class PlainAgent:
    """The control arm: the same doer given only the task, with no stakes, rubric, persona, team,
    memory or second attempt. Its one attempt is scored by the same evaluator, so the arms are
    measured alike and any difference is the PiP's doing."""

    def __init__(self, doer: Doer, evaluator: Evaluator, *, consequences: Consequences = Consequences(),
                 judge_independence: str = "vendor") -> None:
        ensure_independent(doer.model, evaluator.rubric.evaluator_models, judge_independence)
        self._doer = doer
        self._evaluator = evaluator
        self._consequences = consequences

    def run(self, task: str) -> Outcome:
        artifact = self._doer.do(Brief(task, 1, (), task), None)
        submission = Submission(artifact, artifact.risks)
        scorecard = self._evaluator.evaluate(submission)
        record = IterationRecord(1, submission, scorecard, self._consequences.reward(scorecard), {})
        return Outcome(self._consequences.is_retained(scorecard), self._consequences.final_reward(scorecard),
                       (record,))
