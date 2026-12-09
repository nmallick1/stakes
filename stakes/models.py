"""Model identity, so the evaluator's judges are provably independent of the doer.

A model grading work from its own family shares that family's blind spots and biases (self-preference),
so a judge must not share the doer's vendor, or at the very least its model.
"""
import re
from dataclasses import dataclass
from typing import Callable, Iterable

_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.:@-]*")
INDEPENDENCE_LEVELS = ("vendor", "model")


def parse_model_id(model_id: object) -> tuple[str, str]:
    """'vendor/model' -> (vendor, model), lowercased."""
    normalized = model_id.strip().lower() if isinstance(model_id, str) else ""
    if not _MODEL_ID.fullmatch(normalized):
        raise ValueError(f"model id must look like 'vendor/model', got {model_id!r}")
    vendor, name = normalized.split("/", 1)
    return vendor, name


@dataclass(frozen=True)
class Model:
    """An LLM endpoint with its identity. `complete`: prompt in, completion out (use temperature 0 for judges)."""
    id: str
    complete: Callable[[str], str]

    def __post_init__(self) -> None:
        parse_model_id(self.id)

    def __call__(self, prompt: str) -> str:
        return self.complete(prompt)


def ensure_independent(doer_model: str, judge_models: Iterable[str], level: str = "vendor") -> None:
    """Raise unless every judge differs from the doer at `level`: 'vendor' (default) or 'model'."""
    if level not in INDEPENDENCE_LEVELS:
        raise ValueError(f"independence level must be one of {INDEPENDENCE_LEVELS}, got {level!r}")
    doer = parse_model_id(doer_model)
    for judge_model in judge_models:
        judge = parse_model_id(judge_model)
        if judge[0] == doer[0] and (level == "vendor" or judge == doer):
            raise ValueError(f"judge {judge_model!r} is not independent of doer {doer_model!r}: the judge's {level} "
                             "must differ, or it shares the doer's blind spots and favors its own family's work")
