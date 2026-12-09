"""Runs every specialist independently and in parallel against the same artifact."""
import logging
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import AbstractSet, Optional, Protocol, Sequence

from .domain import Artifact, Finding
from .evaluation import measure_safely
from .roles import Role
from .rubric import Rubric

log = logging.getLogger(__name__)


class Reviewer(Protocol):
    """Backend (e.g. an LLM) that performs one role's review.

    Implementations must give each call a fresh context containing only the role
    (mandate and checklist of past lessons) and the artifact, never the doer's
    reasoning, so reviews stay independent.
    """

    def review(self, role: Role, artifact: Artifact) -> Sequence[Finding]: ...


class RubricReviewer:
    """Runs the rubric's deterministic checks for the criteria a role owns, i.e. the evaluator's own
    gates before submission, plus an optional reviewer (e.g. an LLM) for what code cannot check.
    `checks`: only the deterministic checks with these names (default: all), e.g. {"tests"} for work in
    progress, which must keep the system working but is not yet expected to be complete."""

    def __init__(self, rubric: Rubric, reviewer: Optional[Reviewer] = None, *,
                 checks: Optional[AbstractSet[str]] = None) -> None:
        self._rubric = rubric
        self._reviewer = reviewer
        self._checks = checks

    def review(self, role: Role, artifact: Artifact) -> list[Finding]:
        findings = [finding
                    for criterion in self._rubric.criteria if criterion.id in role.owns
                    for check in criterion.checks
                    if check.deterministic and (self._checks is None or check.name in self._checks)
                    for finding in measure_safely(check, criterion, artifact).findings]
        return findings + list(self._reviewer.review(role, artifact)) if self._reviewer else findings


@dataclass(frozen=True)
class Review:
    findings: tuple[Finding, ...]
    # Criteria whose owners' reviews did not complete. Kept apart from findings: an unknown is not an
    # issue someone found, and it must block, not merely be disclosed.
    unreviewed: frozenset[str] = frozenset()

    def blocking(self, nit_severity: int = 0) -> tuple[Finding, ...]:
        return blocking(self.findings, nit_severity)


def blocking(findings: Sequence[Finding], nit_severity: int = 0) -> tuple[Finding, ...]:
    """The findings worth another revision: above `nit_severity`, or gated. Nits are disclosed, not
    chased: an LLM reviewer always finds one more, and chasing them drives scope creep."""
    return tuple(f for f in findings if f.severity > nit_severity or f.gate)


def convene(team: Sequence[Role], reviewer: Reviewer, artifact: Artifact,
            timeout_s: Optional[float] = None) -> Review:
    if not team:
        return Review(())
    pool = ThreadPoolExecutor(max_workers=len(team))
    try:
        futures = [(role, pool.submit(reviewer.review, role, artifact)) for role in team]
        wait([future for _, future in futures], timeout=timeout_s)
        findings: list[Finding] = []
        unreviewed: set[str] = set()
        for role, future in futures:
            if future.done() and future.exception() is None:
                findings += future.result()
            else:
                unreviewed |= role.owns
                log.warning("%s review incomplete: %s", role.name,
                            repr(future.exception()) if future.done() else f"no reply within {timeout_s}s")
        return Review(tuple(findings), frozenset(unreviewed))
    finally:
        # Never block on a hung backend. Python cannot kill a running thread, so
        # backends should also enforce their own deadlines to release resources.
        pool.shutdown(wait=False, cancel_futures=True)
