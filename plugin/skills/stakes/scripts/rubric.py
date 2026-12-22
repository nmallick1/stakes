"""Rubric schema, code-first rules, saved per-work-type rubrics, and the lock.

A criterion is scored 0-7 (7 best) and declares how it is measured:
    A  code check decides it (exit code 0 = pass)
    B  code checks structured facts in the deliverable
    M  code measures quality: the check prints a number, mapped to 0-7 through the criterion's `points`
    H  contextual criterion: human assessment in v2, advisory review in v3
    C/D  legacy evaluator-judged criteria
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import proctree
import state
from brief import acceptance_ids, brief_path, digest, verify_plan

LEVELS = ("A", "B", "C", "D", "H", "M")
GATE_LEVELS = ("A", "B")  # pass/fail completeness checks
CODE_LEVELS = ("A", "B", "M")  # decided by a command, never by judgment
GATES = ("hard", "instant")
MIN_CODE_SHARE = {"code": 0.6, "document": 0.4}
TARGET_METRIC_SHARE = 0.7  # of the quality weight (M + H), the share measured by math
REPO_SPECIFIC = ("check", "timeout")  # not carried into a saved rubric


def code_share(criteria: list[dict]) -> float:
    total = sum(c["weight"] for c in criteria)
    return sum(c["weight"] for c in criteria if c["level"] in CODE_LEVELS) / total if total else 0.0


def metric_share(criteria: list[dict]) -> float | None:
    """Share of the quality weight (M and H criteria) that is measured by math, or None without either."""
    quality = [c for c in criteria if c.get("level") in ("M", "H")]
    total = sum(c["weight"] for c in quality)
    return sum(c["weight"] for c in quality if c["level"] == "M") / total if total else None


def metric_share_note(criteria: list[dict]) -> dict:
    """The rubric's math-measured quality share and, below the target, a warning to show the user."""
    share = metric_share(criteria)
    note: dict = {"metric_share": None if share is None else round(share, 2),
                  "metric_share_target": TARGET_METRIC_SHARE}
    if share is not None and share < TARGET_METRIC_SHARE:
        note["metric_share_warning"] = (
            f"only {share:.0%} of the quality weight is measured by math (target "
            f"{TARGET_METRIC_SHARE:.0%}); look for more domain metrics, or tell the user why the rest needs judgment")
    return note


def points_errors(points: object) -> list[str]:
    """`points` maps scores ('0'..'7', at least '0' and '7') to measured values, monotonic in one direction."""
    if not isinstance(points, dict) or not {"0", "7"} <= set(points) or not set(points) <= {str(n) for n in range(8)}:
        return ["level M needs 'points' mapping scores '0' and '7' (and optionally others) to measured values"]
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in points.values()):
        return ["'points' values must be numbers"]
    values = [points[k] for k in sorted(points, key=int)]
    pairs = list(zip(values, values[1:]))
    if not (all(a < b for a, b in pairs) or all(a > b for a, b in pairs)):
        return ["'points' values must strictly increase or strictly decrease from score 0 to 7"]
    return []


def metric_score(points: dict, value: float) -> float:
    """Piecewise-linear score 0-7 for a measured value; values beyond the ends are clamped."""
    anchors = sorted(((float(v), int(k)) for k, v in points.items()))
    if value <= anchors[0][0]:
        return float(anchors[0][1])
    if value >= anchors[-1][0]:
        return float(anchors[-1][1])
    for (x0, s0), (x1, s1) in zip(anchors, anchors[1:]):
        if x0 <= value <= x1:
            return round(s0 + (s1 - s0) * (value - x0) / (x1 - x0), 2)
    raise AssertionError("unreachable")


def validate(rubric: dict, work_type: str, ac_ids: list[str] | None = None,
             human_assessment: bool = False) -> list[str]:
    errors: list[str] = []
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        return ["rubric has no criteria"]
    seen: set[str] = set()
    covered: set[str] = set()
    for i, c in enumerate(criteria):
        if not isinstance(c, dict):
            errors.append(f"criterion #{i + 1}: must be an object")
            continue
        cid = c.get("id") or f"#{i + 1}"
        where = f"criterion {cid}"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(c.get("id", ""))):
            errors.append(f"{where}: id must be lowercase kebab-case")
        if cid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(cid)
        if not str(c.get("title", "")).strip():
            errors.append(f"{where}: missing title")
        level = c.get("level")
        if level not in LEVELS:
            errors.append(f"{where}: level must be one of {', '.join(LEVELS)}")
        elif human_assessment and level in ("C", "D"):
            errors.append(f"{where}: use H for contextual review, not an LLM judgment gate")
        elif not human_assessment and level == "H":
            errors.append(f"{where}: H requires the human-assessment workflow")
        elif not human_assessment and level == "M":
            errors.append(f"{where}: M is not supported in legacy runs")
        if level == "M":
            errors += [f"{where}: {e}" for e in points_errors(c.get("points"))]
        elif "points" in c:
            errors.append(f"{where}: only M criteria have 'points'")
        weight = c.get("weight")
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
            errors.append(f"{where}: weight must be a positive number")
        anchors = c.get("anchors") or {}
        if not {"0", "7"} <= set(anchors) or not set(anchors) <= {str(n) for n in range(8)}:
            errors.append(f"{where}: anchors must describe at least scores 0 and 7 (keys '0'..'7')")
        if level in CODE_LEVELS and not str(c.get("check", "")).strip():
            errors.append(f"{where}: level {level} needs a 'check' command")
        if level not in CODE_LEVELS and c.get("check"):
            errors.append(f"{where}: only A/B/M criteria run checks")
        timeout = c.get("timeout")
        if timeout is not None and (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
                                    or timeout <= 0):
            errors.append(f"{where}: timeout must be a positive number of seconds")
        if level in ("C", "D", "H") and len(str(c.get("reason", "")).strip()) < 20:
            errors.append(f"{where}: level {level} needs a 'reason' why code cannot measure it")
        if c.get("gate") is not None and (c["gate"] not in GATES or level not in GATE_LEVELS):
            errors.append(f"{where}: gate must be 'hard' or 'instant' and only on A/B criteria")
        if human_assessment and c.get("gate") == "instant":
            errors.append(f"{where}: instant gates are not supported; allow one correction attempt")
        acs = c.get("ac") or []
        covered.update(acs)
        if not acs:
            sources = c.get("sources") or []
            if not sources or not all(str(s.get("url", "")).startswith("https://") and s.get("title")
                                      and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s.get("accessed", "")))
                                      for s in sources):
                errors.append(f"{where}: a general criterion needs sources with title, https url and "
                              "accessed date (YYYY-MM-DD); a task criterion lists its 'ac' ids instead")
    if errors:
        return errors
    minimum = MIN_CODE_SHARE.get(work_type, MIN_CODE_SHARE["document"])
    share = code_share(criteria)
    if not human_assessment and share < minimum:
        errors.append(f"code-measured share is {share:.0%}; {work_type} work needs at least {minimum:.0%} "
                      "of the weight at level A or B. Redesign criteria to be checkable by code.")
    if ac_ids is not None:
        errors += [f"{ac} is not scored by any criterion" for ac in ac_ids if ac not in covered]
        errors += [f"criteria reference unknown {ac}" for ac in sorted(covered - set(ac_ids))]
    return errors


def canonical(rubric: dict) -> str:
    return json.dumps(rubric, sort_keys=True, separators=(",", ":"))


def fingerprint(rubric: dict, brief_hash: str) -> str:
    return hashlib.sha256((canonical(rubric) + brief_hash).encode("utf-8")).hexdigest()


def rubric_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "rubric.json"


def load(run_id: str) -> dict:
    try:
        return json.loads(rubric_path(run_id).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"rubric.json is not valid JSON: {exc}") from exc


def _approval_data(record: dict) -> tuple[dict, str]:
    if record.get("workflow_version") != 3:
        raise ValueError("separate rubric approval applies only to workflow version 3")
    if record.get("attempt") or record.get("pending"):
        raise ValueError("attempts have started; the rubric cannot change")
    text = brief_path(record["id"]).read_text(encoding="utf-8")
    if not record.get("brief_hash") or digest(text) != record["brief_hash"]:
        raise ValueError("confirm the current brief before approving the rubric")
    rubric = load(record["id"])
    errors = validate(rubric, record["work_type"], acceptance_ids(text), human_assessment=True)
    if errors:
        raise ValueError("rubric fails validation:\n- " + "\n- ".join(errors))
    return rubric, fingerprint(rubric, record["brief_hash"])


def present(run_id: str, session: str | None) -> dict:
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "rubric")
        _, value = _approval_data(record)
        def change(r: dict) -> None:
            r["rubric_approval_hash"] = r["plan_hash"] = r["approved_rubric_hash"] = None
            r["preflight_hash"] = r["rubric_hash"] = None
            state.wait_for_approval(r, "rubric", value)
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def approve(run_id: str, session: str | None) -> dict:
    """Record the fingerprint of a rubric approved before planning."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        rubric, value = _approval_data(record)
        general = [{k: v for k, v in c.items() if k not in REPO_SPECIFIC}
                   for c in rubric["criteria"] if not c.get("ac")]
        saved = state.read_json(saved_path(record["work_type"], record.get("profile")), {})
        needs_approval = bool(general and general != saved.get("criteria"))
        def change(r: dict) -> None:
            state.finish_approval(r, "rubric", value,
                                  required=bool(r.get("intake") and needs_approval))
            if r.get("rubric_approval_hash") != value:
                r["plan_hash"] = None
                r["approved_rubric_hash"] = None
                r["preflight_hash"] = None
                r["rubric_hash"] = None
            r["rubric_approval_hash"] = value
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def lock(run_id: str, session: str | None) -> dict:
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if record["status"] != "in_progress":
            raise ValueError(f"run is {record['status']}")
        if not record.get("brief_hash"):
            raise ValueError("confirm the brief before locking the rubric")
        if record["attempt"] > 0 or record.get("pending"):
            raise ValueError("attempts have started; the rubric stays as locked")
        rubric = load(run_id)
        ac_ids = acceptance_ids(brief_path(run_id).read_text(encoding="utf-8"))
        verify_plan(record)
        errors = validate(rubric, record["work_type"], ac_ids, record.get("workflow_version") in (2, 3))
        if not errors:
            for criterion in rubric["criteria"]:
                if criterion["level"] not in CODE_LEVELS:
                    continue
                try:
                    proctree.validate(criterion["check"])
                except ValueError as exc:
                    errors.append(f"criterion {criterion['id']}: {exc}")
        if errors:
            raise ValueError("rubric fails validation:\n- " + "\n- ".join(errors))
        if record.get("preflight_hash") != fingerprint(rubric, record["brief_hash"]):
            raise ValueError("run preflight-checks and review its results before locking this rubric")
        if record.get("workflow_version") == 3:
            from runs import ensure_worktree
            ensure_worktree(record)

        def change(r: dict) -> None:
            r["rubric_hash"] = fingerprint(rubric, r["brief_hash"])
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def verify_locked(record: dict) -> dict:
    """The rubric as locked; fails if the rubric or the brief changed since."""
    verify_plan(record)
    rubric = load(record["id"])
    if not record.get("rubric_hash") or fingerprint(rubric, record["brief_hash"]) != record["rubric_hash"]:
        raise ValueError("rubric or brief changed after locking; scores would not be comparable")
    if digest(brief_path(record["id"]).read_text(encoding="utf-8")) != record["brief_hash"]:
        raise ValueError("brief.md changed after confirmation")
    return rubric


BUILTIN_DIR = state.SKILL_DIR / "rubrics"


def saved_path(work_type: str, profile: str | None = None) -> Path:
    if profile is None:
        return state.home() / "rubrics" / f"{work_type}.json"
    _, slug, key = state.profile_key(profile)
    return state.home() / "rubrics" / f"{work_type}-{slug}-{key}.json"


def builtin(work_type: str, profile: str) -> dict | None:
    """The general rubric shipped with Stakes for this profile, if any, with inherited criteria first.

    A shipped rubric is a seed, not an approval: the user approves it once like any new rubric.
    """
    normalized, slug, _ = state.profile_key(profile)
    path = BUILTIN_DIR / f"{work_type}-{slug}.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if state.profile_key(data["profile"])[0] != normalized or data["work_type"] != work_type:
        return None
    criteria = list(data["criteria"])
    if data.get("extends"):
        base = builtin(work_type, data["extends"])
        if base is None:
            raise ValueError(f"shipped rubric {path.name} extends unknown profile {data['extends']!r}")
        criteria = base["criteria"] + criteria
    return {"work_type": work_type, "profile": data["profile"], "criteria": criteria}


def general_errors(rubric: dict, work_type: str, human_assessment: bool = True) -> list[str]:
    """Validation errors for general criteria kept apart from any repository's check commands."""
    return [e for e in validate(rubric, work_type, human_assessment=human_assessment)
            if "code-measured share" not in e and "needs a 'check' command" not in e]


def save_general(run_id: str) -> Path:
    """Save the run's general (source-cited) criteria as the approved rubric for its work type.

    Check commands belong to one repository's toolchain, so they are not saved; each run writes its
    own `check` for every A/B criterion before locking.
    """
    record = state.get_run(run_id)
    if record.get("workflow_version") in (2, 3):
        verify_locked(record)
    general = [{k: v for k, v in c.items() if k not in REPO_SPECIFIC}
               for c in load(run_id)["criteria"] if not c.get("ac")]
    if not general:
        raise ValueError("the rubric has no general criteria to save")
    rubric = {"work_type": record["work_type"], "profile": record.get("profile"),
              "approved": state.now(), "criteria": general}
    errors = general_errors(rubric, record["work_type"], record.get("workflow_version") in (2, 3))
    if errors:
        raise ValueError("general criteria fail validation:\n- " + "\n- ".join(errors))
    path = saved_path(record["work_type"], record.get("profile"))
    with state.locked(path):
        state.write_json(path, rubric)
    return path
