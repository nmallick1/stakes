"""Rubric schema, code-first rules, saved per-work-type rubrics, and the lock.

A criterion is scored 0-7 (7 best) and declares how it is measured:
    A  code check decides it (exit code 0 = pass)
    B  an LLM extracts facts to a file, and a code check verifies and scores them
    C  judged, but a below-bar score must carry proof (e.g. a failing test or a quoted line)
    D  pure judgment, with a stated reason why code cannot measure it
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import proctree
import state
from brief import acceptance_ids, brief_path, digest

LEVELS = ("A", "B", "C", "D")
CODE_LEVELS = ("A", "B")
GATES = ("hard", "instant")
MIN_CODE_SHARE = {"code": 0.6, "document": 0.4}
REPO_SPECIFIC = ("check", "timeout")  # not carried into a saved rubric


def code_share(criteria: list[dict]) -> float:
    total = sum(c["weight"] for c in criteria)
    return sum(c["weight"] for c in criteria if c["level"] in CODE_LEVELS) / total if total else 0.0


def validate(rubric: dict, work_type: str, ac_ids: list[str] | None = None) -> list[str]:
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
        weight = c.get("weight")
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
            errors.append(f"{where}: weight must be a positive number")
        anchors = c.get("anchors") or {}
        if not {"0", "7"} <= set(anchors) or not set(anchors) <= {str(n) for n in range(8)}:
            errors.append(f"{where}: anchors must describe at least scores 0 and 7 (keys '0'..'7')")
        if level in CODE_LEVELS and not str(c.get("check", "")).strip():
            errors.append(f"{where}: level {level} needs a 'check' command")
        if level not in CODE_LEVELS and c.get("check"):
            errors.append(f"{where}: only A/B criteria run checks")
        timeout = c.get("timeout")
        if timeout is not None and (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
                                    or timeout <= 0):
            errors.append(f"{where}: timeout must be a positive number of seconds")
        if level in ("C", "D") and len(str(c.get("reason", "")).strip()) < 20:
            errors.append(f"{where}: level {level} needs a 'reason' why code cannot measure it")
        if c.get("gate") is not None and (c["gate"] not in GATES or level not in CODE_LEVELS):
            errors.append(f"{where}: gate must be 'hard' or 'instant' and only on A/B criteria")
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
    if share < minimum:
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


def lock(run_id: str, session: str | None) -> dict:
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if not record.get("brief_hash"):
            raise ValueError("confirm the brief before locking the rubric")
        if record["attempt"] > 0 or record.get("pending"):
            raise ValueError("attempts have started; the rubric stays as locked")
        rubric = load(run_id)
        ac_ids = acceptance_ids(brief_path(run_id).read_text(encoding="utf-8"))
        errors = validate(rubric, record["work_type"], ac_ids)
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

        def change(r: dict) -> None:
            r["rubric_hash"] = fingerprint(rubric, r["brief_hash"])
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def verify_locked(record: dict) -> dict:
    """The rubric as locked; fails if the rubric or the brief changed since."""
    rubric = load(record["id"])
    if not record.get("rubric_hash") or fingerprint(rubric, record["brief_hash"]) != record["rubric_hash"]:
        raise ValueError("rubric or brief changed after locking; scores would not be comparable")
    if digest(brief_path(record["id"]).read_text(encoding="utf-8")) != record["brief_hash"]:
        raise ValueError("brief.md changed after confirmation")
    return rubric


def saved_path(work_type: str) -> Path:
    return state.home() / "rubrics" / f"{work_type}.json"


def save_general(run_id: str) -> Path:
    """Save the run's general (source-cited) criteria as the approved rubric for its work type.

    Check commands belong to one repository's toolchain, so they are not saved; each run writes its
    own `check` for every A/B criterion before locking.
    """
    record = state.get_run(run_id)
    general = [{k: v for k, v in c.items() if k not in REPO_SPECIFIC}
               for c in load(run_id)["criteria"] if not c.get("ac")]
    if not general:
        raise ValueError("the rubric has no general criteria to save")
    rubric = {"work_type": record["work_type"], "approved": state.now(), "criteria": general}
    errors = [e for e in validate(rubric, record["work_type"])
              if "code-measured share" not in e and "needs a 'check' command" not in e]
    if errors:
        raise ValueError("general criteria fail validation:\n- " + "\n- ".join(errors))
    path = saved_path(record["work_type"])
    with state.locked(path):
        state.write_json(path, rubric)
    return path
