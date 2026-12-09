"""Numeric consequences of the PiP: shaped per-iteration reward and the final verdict."""
from dataclasses import dataclass

from .domain import Scorecard


@dataclass(frozen=True)
class Consequences:
    retain_threshold: float = 0.75  # minimum overall goodness to keep the job
    metric_floor: float = 0.3       # no single metric may be this bad, whatever the average
    retained: float = 100.0
    terminated: float = -100.0

    def __post_init__(self) -> None:
        if not (0.0 <= self.metric_floor <= 1.0 and 0.0 <= self.retain_threshold <= 1.0):
            raise ValueError("retain_threshold and metric_floor must be in [0, 1]")

    def reward(self, scorecard: Scorecard) -> float:
        """Margin to the nearest firing condition: >= 0 when the work would be retained.

        Taking the min means a critical weakness can never be offset by a high average. A triggered
        gate costs a whole point per level (HARD_FAIL 1, INSTANT_FAIL 2), so gated work always ranks
        below work that merely scored low.
        """
        margin = min(scorecard.overall - self.retain_threshold, min(scorecard.goodness.values()) - self.metric_floor)
        return margin - (scorecard.gate or 0)

    def is_retained(self, scorecard: Scorecard) -> bool:
        return scorecard.gate is None and self.reward(scorecard) >= 0

    def final_reward(self, scorecard: Scorecard) -> float:
        return self.retained if self.is_retained(scorecard) else self.terminated
