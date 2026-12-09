"""Records of a PiP run: one JSON-ready row per attempt (what was submitted, how it scored, the
consequence) and what the run cost, by role. Shared by every harness, so runs stay comparable."""
import time
from typing import Any, Callable

from .domain import Artifact, Finding, Outcome


def attempt_rows(outcome: Outcome, patch_of: Callable[[Artifact], str]) -> list[dict]:
    rows = []
    for record in outcome.history:
        artifact, scorecard = record.submission.artifact, record.scorecard
        final = record is outcome.history[-1]
        rows.append({
            "attempt": record.iteration, "reward": record.reward, "overall": scorecard.overall,
            "gate": scorecard.gate.name if scorecard.gate else None, "ratings": dict(scorecard.ratings),
            "team": list(record.team), "summary": artifact.content, "patch": patch_of(artifact),
            "disclosed": [finding_record(f) for f in record.submission.disclosed_risks],
            "feedback": [finding_record(f) for f in scorecard.feedback],
            "breaches": [{"gate": b.gate.name, "criterion": b.criterion, "reason": b.reason} for b in scorecard.breaches],
            "final": final, "retained": outcome.retained if final else None,
        })
    return rows


def finding_record(finding: Finding) -> dict:
    return {"criterion": finding.criterion, "severity": finding.severity, "summary": finding.summary,
            "role": finding.role, "gate": finding.gate.name if finding.gate else None}


def metered(runtime: Any, started: float) -> dict:
    """What the work since `started` (a time.monotonic() value) and the runtime's last drain cost."""
    return {"wall_seconds": time.monotonic() - started,
            "by_role": {role: usage.as_dict() for role, usage in runtime.drain_usage().items()}}


def final_usage(row: dict) -> dict[str, dict]:
    return row.get("usage", {}).get("by_role", {})


def add_usage(*usages: dict) -> dict:
    total: dict = {}
    for usage in usages:
        for name, value in usage.items():
            total[name] = total.get(name, 0) + value
    return total


def verdict_line(row: dict) -> str:
    """One line for a finished run's final row: the consequence and what it cost."""
    spent = add_usage(*final_usage(row).values())
    return (f"{'RETAINED' if row['retained'] else 'FIRED'} after {row['attempt']} attempt(s); "
            f"{spent.get('premium_requests', 0):.1f} premium requests, "
            f"{spent.get('input_tokens', 0) + spent.get('output_tokens', 0):,} tokens, "
            f"{row.get('usage', {}).get('wall_seconds', 0) / 60:.0f} min"
            f"{'; error: ' + row['error'] if 'error' in row else ''}")
