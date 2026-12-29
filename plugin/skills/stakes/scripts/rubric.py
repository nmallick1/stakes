"""Rubric schema, code-first rules, saved per-work-type rubrics, and the lock.

A criterion is scored 0-7 (7 best) and declares how it is measured:
    A  code check decides it (exit code 0 = pass)
    B  code checks structured facts in the deliverable
    M  code measures quality: the check prints a number, mapped to 0-7 through the criterion's `points`
    H  contextual criterion code cannot measure: advisory, judged by the independent evaluator
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import proctree
import state
from brief import acceptance_ids, brief_path, check, digest, presentable_plan_digest, verify_plan

LEVELS = ("A", "B", "H", "M")
GATE_LEVELS = ("A", "B")  # pass/fail completeness checks
CODE_LEVELS = ("A", "B", "M")  # decided by a command, never by judgment
TARGET_METRIC_SHARE = 0.7  # of the quality weight (M + H), the share measured by math
REPO_SPECIFIC = ("check", "timeout")  # not carried into a saved rubric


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


def validate(rubric: dict, ac_ids: list[str] | None = None) -> list[str]:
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
        if level == "H" and len(str(c.get("reason", "")).strip()) < 20:
            errors.append(f"{where}: level H needs a 'reason' why code cannot measure it")
        if c.get("gate") is not None and (c["gate"] != "hard" or level not in GATE_LEVELS):
            errors.append(f"{where}: gate must be 'hard' and only on A/B criteria")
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
    if ac_ids is not None:
        errors += [f"{ac} is not scored by any criterion" for ac in ac_ids if ac not in covered]
        errors += [f"criteria reference unknown {ac}" for ac in sorted(covered - set(ac_ids))]
    return errors


def canonical(rubric: dict) -> str:
    return json.dumps(rubric, sort_keys=True, separators=(",", ":"))


def checks_dir(run_id: str) -> Path:
    return state.run_dir(run_id) / "checks"


def checks_fingerprint(run_id: str) -> str:
    root = checks_dir(run_id)
    if root.is_symlink():
        raise ValueError("run checks folder must not be a symlink")
    if not root.exists():
        return hashlib.sha256(b"").hexdigest()
    if not root.is_dir():
        raise ValueError("run checks path must be a directory")

    digest = hashlib.sha256()
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        if path.is_symlink():
            raise ValueError(f"run check files must not be symlinks: {path.relative_to(root)}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f"run checks contain a non-file entry: {path.relative_to(root)}")
        name = path.relative_to(root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def fingerprint(rubric: dict, brief_hash: str, checks_hash: str = "") -> str:
    """Identity of the rubric and its protected check files exactly as locked."""
    return hashlib.sha256((canonical(rubric) + brief_hash + checks_hash).encode("utf-8")).hexdigest()


def approval_fingerprint(rubric: dict, brief_hash: str) -> str:
    """Identity of what the user approves: the brief and the criteria, but not the check commands.

    Commands are repository plumbing covered by the plan approval, so fixing one that fails its
    rehearsal does not ask the user to approve the rubric again.
    """
    criteria = [{k: v for k, v in c.items() if k not in REPO_SPECIFIC} for c in rubric.get("criteria", [])]
    return fingerprint({**rubric, "criteria": criteria}, brief_hash)


def general_criteria(rubric: dict) -> list[dict]:
    return [{k: v for k, v in c.items() if k not in REPO_SPECIFIC} for c in rubric["criteria"] if not c.get("ac")]


def rubric_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "rubric.json"


def load(run_id: str) -> dict:
    try:
        return json.loads(rubric_path(run_id).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"rubric.json is not valid JSON: {exc}") from exc


def _approval_data(record: dict) -> tuple[str, str, bool]:
    """The brief's hash, the approval fingerprint, and whether the user must approve it.

    The rubric can change only until the plan is approved. Approval is skipped only when the rubric's
    general criteria are exactly the ones the user approved before for this profile and work type;
    then the brief rides on the plan approval. A rubric without general criteria always needs
    approval, so dropping them can't happen unseen.
    """
    state.require_plan_open(record)
    if not record.get("profile") or not record.get("work_type"):
        raise ValueError("choose the professional and work type first")
    text = brief_path(record["id"]).read_text(encoding="utf-8")
    errors = check(text)
    if errors:
        raise ValueError("brief fails its checks:\n- " + "\n- ".join(errors))
    rubric = load(record["id"])
    errors = validate(rubric, acceptance_ids(text))
    if errors:
        raise ValueError("rubric fails validation:\n- " + "\n- ".join(errors))
    general = general_criteria(rubric)
    saved = state.read_json(saved_path(record["work_type"], record.get("profile")), {})
    brief_hash = digest(text)
    return brief_hash, approval_fingerprint(rubric, brief_hash), not general or general != saved.get("criteria")


def _reset_after_rubric(r: dict) -> None:
    r["plan_hash"] = r["approved_rubric_hash"] = r["preflight_hash"] = r["rubric_hash"] = None
    r["commands_approved"] = False


def present(run_id: str, session: str | None, with_plan: bool = False) -> dict:
    """Show the rubric with its brief. Already-approved general criteria need no second approval.

    `with_plan` shows a revised rubric together with the plan written for it, so one reply approves
    both: the plan is recorded as presented now, and approving the rubric leaves it awaiting confirm-plan.
    """
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "rubric")
        brief_hash, value, needed = _approval_data(record)
        plan = presentable_plan_digest(run_id) if with_plan else None

        def change(r: dict) -> None:
            _reset_after_rubric(r)
            r["rubric_approval_hash"] = None
            r["brief_hash"] = brief_hash
            r["plan_shown_hash"] = None
            if needed:
                state.wait_for_approval(r, "rubric", value)
                r["plan_shown_hash"] = plan
            else:
                r["rubric_presented_hash"] = None
                r["rubric_approval_hash"] = value
                if r.get("pending_approval") == "rubric":
                    r["pending_approval"] = None
                    r["status"], r["reason"] = "in_progress", ""
                if plan:
                    state.wait_for_approval(r, "plan", f"{plan}:{value}")
            state.remember_session(r, session)
        return {**state.update_run(run_id, change), "approval_needed": needed}


def approve(run_id: str, session: str | None) -> dict:
    """Record the user's approval of the presented rubric and brief, and of a plan shown with them."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        brief_hash, value, _ = _approval_data(record)
        plan = record.get("plan_shown_hash")
        if plan and presentable_plan_digest(run_id) != plan:
            raise ValueError("the plan changed after it was presented; present the rubric and plan again")

        def change(r: dict) -> None:
            state.finish_approval(r, "rubric", value)
            _reset_after_rubric(r)
            r["brief_hash"] = brief_hash
            r["rubric_approval_hash"] = value
            r["plan_shown_hash"] = None
            if plan:
                state.wait_for_approval(r, "plan", f"{plan}:{value}")
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def lock(run_id: str, session: str | None) -> dict:
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if record["status"] != "in_progress":
            raise ValueError(f"run is {record['status']}")
        if record["attempt"] > 0 or record.get("pending"):
            raise ValueError("attempts have started; the rubric stays as locked")
        verify_plan(record)
        rubric = load(run_id)
        errors = validate(rubric, acceptance_ids(brief_path(run_id).read_text(encoding="utf-8")))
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
        if record.get("preflight_hash") != fingerprint(
                rubric, record["brief_hash"], checks_fingerprint(run_id)):
            raise ValueError("run preflight-checks and review its results before locking this rubric")
        from runs import ensure_worktree
        ensure_worktree(record)

        def change(r: dict) -> None:
            r["rubric_hash"] = fingerprint(rubric, r["brief_hash"], checks_fingerprint(run_id))
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def verify_locked(record: dict) -> dict:
    """The rubric and protected check files as locked; fail if either changed since."""
    verify_plan(record)
    rubric = load(record["id"])
    if (not record.get("rubric_hash")
            or fingerprint(rubric, record["brief_hash"], checks_fingerprint(record["id"])) != record["rubric_hash"]):
        raise ValueError("rubric, brief or protected check files changed after locking; scores would not be comparable")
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


def general_errors(rubric: dict) -> list[str]:
    """Validation errors for general criteria kept apart from any repository's check commands."""
    return [e for e in validate(rubric) if "needs a 'check' command" not in e]


def save_general(run_id: str) -> Path:
    """Save the run's general (source-cited) criteria as the approved rubric for its profile and work type.

    Check commands belong to one repository's toolchain, so they are not saved; each run writes its
    own `check` for every A/B/M criterion before locking.
    """
    record = state.get_run(run_id)
    verify_locked(record)
    general = general_criteria(load(run_id))
    if not general:
        raise ValueError("the rubric has no general criteria to save")
    rubric = {"work_type": record["work_type"], "profile": record.get("profile"),
              "approved": state.now(), "criteria": general}
    errors = general_errors(rubric)
    if errors:
        raise ValueError("general criteria fail validation:\n- " + "\n- ".join(errors))
    path = saved_path(record["work_type"], record.get("profile"))
    with state.locked(path):
        state.write_json(path, rubric)
    return path
