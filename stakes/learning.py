"""Reward-based learning within a challenge: shift attention toward the criteria scored worst."""
import math
from types import MappingProxyType
from typing import Iterable, Mapping, Sequence

from .domain import Finding, Scorecard


class AttentionLearner:
    """Multiplicative-weights update over rubric criteria.

    Each criterion's reward is its goodness g in [0, 1]. After an evaluation,
    w[c] *= exp(rate * (1 - g[c])) and weights are renormalized, so weaknesses that persist
    across iterations compound in priority. Knowledge across challenges lives in memory instead.
    """

    def __init__(self, criteria: Sequence[str], learning_rate: float = 1.0) -> None:
        if not criteria or learning_rate < 0:
            raise ValueError("need at least one criterion and learning_rate >= 0")
        self._rate = learning_rate
        self._weights = {c: 1.0 / len(criteria) for c in criteria}

    @property
    def weights(self) -> Mapping[str, float]:
        return MappingProxyType(dict(self._weights))

    def update(self, scorecard: Scorecard) -> None:
        for criterion, goodness in scorecard.goodness.items():
            self._weights[criterion] *= math.exp(self._rate * (1.0 - goodness))
        total = sum(self._weights.values())
        self._weights = {c: w / total for c, w in self._weights.items()}

    def priority(self, finding: Finding) -> float:
        # Scaled so that with uniform weights, priority == severity.
        uniform = 1.0 / len(self._weights)
        return finding.severity * self._weights.get(finding.criterion, uniform) / uniform

    def prioritize(self, findings: Iterable[Finding]) -> tuple[Finding, ...]:
        """Gated findings first (they fail the attempt outright), then by learned priority."""
        return tuple(sorted(findings, key=lambda f: (f.gate or 0, self.priority(f)), reverse=True))
