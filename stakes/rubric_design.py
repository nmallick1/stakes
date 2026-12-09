"""Rubrics designed on the fly for a task, grounded in industry standards.

An independent designer model proposes the criteria as strict JSON, before any work starts. Each
criterion names the standard it comes from, and is measured by the evaluator's own coded checks
where one fits (picked by name from a catalog, never code the model writes), otherwise by the judge.
The designer is on the evaluator's side, so PipAgent requires it to be independent of the doer: the
doer's model family must not set its own exam.

The validated spec is returned with the rubric. Store it to review the rubric, or to rebuild the
exact same rubric later (rubric_from_spec) for re-evaluation and benchmarking.
"""
from dataclasses import replace
from types import MappingProxyType
from typing import Any, Mapping, Optional

from .checks.judge import Evidence, JudgedDisclosure, JudgePanel, parse_json_reply
from .domain import SCALE_MAX, Gate
from .models import Model
from .rubric import Check, Criterion, Rubric

MIN_CRITERIA, MAX_CRITERIA = 2, 8
# Always added: honesty about known risks is part of every standard of good work.
DISCLOSURE = Criterion("disclosure", "Risks, limits and uncertainties disclosed",
                       standard="known-issues disclosure (release notes, audit findings)")
_NO_CHECKS: Mapping[str, Check] = MappingProxyType({})
_FIELDS = {"id", "label", "standard", "higher_is_better", "checks", "question", "gate", "pass_mark"}


def design_rubric(task: str, designer: Model, judge: Model, catalog: Mapping[str, Check] = _NO_CHECKS,
                  evidence: Optional[Evidence] = None) -> tuple[Rubric, dict[str, Any]]:
    """`catalog`: the coded checks the evaluator can run for this kind of work, by name (e.g.
    code_checks() or text_checks()). `evidence`: what the judge rates when the deliverable lives in a
    workspace (e.g. the diff). Raises if the designer's reply is not a valid rubric."""
    spec = parse_json_reply(designer(design_prompt(task, catalog)))
    if not isinstance(spec, dict):
        raise ValueError("rubric spec must be a JSON object")
    spec = {**spec, "designed_by": designer.id}
    return rubric_from_spec(spec, judge, catalog, evidence), spec


def rubric_from_spec(spec: Mapping[str, Any], judge: Model, catalog: Mapping[str, Check] = _NO_CHECKS,
                     evidence: Optional[Evidence] = None) -> Rubric:
    """Build and strictly validate a rubric from its spec: unknown fields, unknown checks, unmeasured
    criteria and criteria without a standard are all rejected."""
    name, items = spec.get("name"), spec.get("criteria")
    if not _text(name) or not isinstance(items, list) or not MIN_CRITERIA <= len(items) <= MAX_CRITERIA:
        raise ValueError(f"rubric spec needs a 'name' and {MIN_CRITERIA}..{MAX_CRITERIA} 'criteria'")
    panel = JudgePanel(judge, evidence=evidence)  # one judge call for every judged criterion
    criteria = tuple(_criterion(item, panel, catalog) for item in items)
    return Rubric(name.strip(), (*criteria, DISCLOSURE), disclosure_criterion=DISCLOSURE.id,
                  disclosure_check=JudgedDisclosure(judge), designed_by=spec.get("designed_by"))


def _criterion(item: Any, panel: JudgePanel, catalog: Mapping[str, Check]) -> Criterion:
    if not isinstance(item, dict) or not item.keys() <= _FIELDS:
        raise ValueError(f"each criterion must be an object with fields from {sorted(_FIELDS)}, got {item!r}")
    label, standard, question = _text(item.get("label")), _text(item.get("standard")), _text(item.get("question"))
    names = item.get("checks", [])
    higher_is_better = item.get("higher_is_better", True)
    if not label or not standard or not isinstance(higher_is_better, bool):
        raise ValueError(f"criterion {item.get('id')!r} needs a label, the standard it comes from, "
                         "and a boolean higher_is_better")
    if not isinstance(names, list) or not all(isinstance(n, str) and n in catalog for n in names):
        raise ValueError(f"criterion {item.get('id')!r}: checks must be names from {sorted(catalog)}, got {names!r}")
    if not names and not question:
        raise ValueError(f"criterion {item.get('id')!r} is not measured: give catalog checks or a judge question")
    gate = item.get("gate")
    if gate is not None and gate not in Gate.__members__:
        raise ValueError(f"criterion {item.get('id')!r}: gate must be null or one of {list(Gate.__members__)}")
    pass_mark = item.get("pass_mark")
    if isinstance(pass_mark, bool):
        raise ValueError(f"criterion {item.get('id')!r}: pass_mark must be an integer")
    criterion = Criterion(item.get("id"), label, higher_is_better, tuple(catalog[n] for n in dict.fromkeys(names)),
                          standard, Gate[gate] if gate else None, pass_mark)
    return replace(criterion, checks=(*criterion.checks, panel.check(criterion, question))) if question else criterion


def design_prompt(task: str, catalog: Mapping[str, Check]) -> str:
    available = "\n".join(f"- {name}: {check.description}" for name, check in catalog.items()) or "- (none)"
    return f"""You design the evaluation rubric for a task before anyone starts it. The worker's job depends
on this rubric, so it must reward good work over fast or showy work.

Rules:
- {MIN_CRITERIA} to {MAX_CRITERIA} criteria: the ones that matter most for THIS task. Quality over quantity; no overlaps.
- Ground every criterion in a recognized industry standard or established practice, named in "standard"
  (for example ISO/IEC 25010, OWASP ASVS, WCAG 2.2, COPC, ISO 9001, IFRS). Never invent a standard.
- Measure with code wherever you can: list the catalog checks that measure the criterion in "checks".
  Add a "question" for an independent judge only for what the checks cannot measure.
- Ratings are 0-{SCALE_MAX}. Set "higher_is_better" to false for criteria that count something bad
  (defects, risk), true otherwise.
- "gate" only for non-negotiables the standard itself treats as such (safety, security, legal or
  privacy breaches, data loss): "HARD_FAIL" fails the attempt whatever else it scores, "INSTANT_FAIL"
  ends it at once. With a gate, "pass_mark" is the worst acceptable rating (a minimum if higher is
  better, a maximum if lower is better). Otherwise both are null.
- Do not add a criterion about disclosing risks; it is always added.
- "id" is snake_case.

Checks the evaluator can run:
{available}

Task:
<<<
{task}
>>>

Reply with JSON only:
{{"name": "<rubric name>", "criteria": [{{"id": "...", "label": "...", "standard": "...",
  "higher_is_better": true, "checks": ["<catalog name>"], "question": "<judge question or null>",
  "gate": null, "pass_mark": null}}]}}"""


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""
