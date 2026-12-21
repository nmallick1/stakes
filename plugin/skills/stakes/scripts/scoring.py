"""Attempt snapshots, automated checks, independent reviews and deterministic verdicts.

Legacy runs preserve the prototype's evaluator-based scoring and thresholds.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import proctree
import rubric as rubrics
import state
from brief import brief_path, verify_plan
from runs import StakesError, git

SCALE_MAX = 7
RETAIN_THRESHOLD = 0.75
METRIC_FLOOR = 0.3
NIT_SEVERITY = 2
PROOF_SEVERITY = 4  # findings at least this severe must carry proof, else they count as a nit
JUDGED_PROOF_BELOW = 6  # a level C score below this must carry proof
GATE_COST = {"hard": 1, "instant": 2}
CHECK_TIMEOUT_S = 900
OUTPUT_TAIL = 4000
VERDICT = "verdict.json"  # written by the evaluator agent only; the guard hook blocks other writers
VERIFICATION = "verification.json"  # written by the verifier agent only; the guard hook blocks other writers
DOER_VERIFICATION = "doer-verification.md"  # the doer's own account: claims for the verifier to check
VERIFICATION_OUTCOMES = ("passed", "failed", "blocked")
CODING_REVIEW_ROLES = ("quality", "simplicity", "robustness", "scalability", "maintainability")


def packet_dir(run_id: str, attempt: int) -> Path:
    return state.run_dir(run_id) / "packets" / f"attempt-{attempt}"


def tag(record: dict, attempt: int) -> str:
    return f"{record['branch']}/attempt-{attempt}"


def _commit_all(worktree: str, message: str) -> None:
    git("add", "-A", cwd=worktree)
    identity: list[str] = []
    for key, fallback in (("user.name", "stakes"), ("user.email", "stakes@localhost")):
        has = subprocess.run(["git", "config", key], cwd=worktree, capture_output=True, text=True).stdout.strip()
        if not has:
            identity += ["-c", f"{key}={fallback}"]
    git(*identity, "commit", "--allow-empty", "-q", "-m", message, cwd=worktree)


def _head(worktree: str) -> str:
    return git("rev-parse", "HEAD", cwd=worktree)


def _snapshot(run_id: str, n: int) -> str:
    return state.read_json(packet_dir(run_id, n) / "meta.json", {})["commit"]


def _require_snapshot(record: dict, n: int, allowed_heads: set[str]) -> None:
    """Checks and the evaluator must see exactly the committed attempt, nothing edited since."""
    worktree = record["worktree"]
    if _head(worktree) not in allowed_heads or git("status", "--porcelain", cwd=worktree):
        raise StakesError(
            f"the worktree no longer matches attempt {n} ({tag(record, n)}). Changes made after "
            f"attempt-done belong to the next attempt: stash or discard them, then rerun this step.")


def _require_running(record: dict) -> None:
    if record["status"] != "in_progress":
        raise StakesError(f"run is {record['status']}")


def attempt_done(run_id: str, session: str | None, verification: str | None = None) -> dict:
    """Snapshot the worktree as the next attempt and build the evaluator's evidence packet.

    `verification` is the doer's own record of using the result end to end; the independent
    verifier treats it as claims to check, never as evidence.
    """
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        _require_running(record)
        if record.get("pending"):
            raise StakesError(f"attempt {record['pending']} is waiting for its verdict; score it first")
        if record["attempt"] >= record["max_attempts"]:
            raise StakesError("no attempts left")
        rubric = rubrics.verify_locked(record)
        if state.verification_required(record) and not (verification and verification.strip()):
            raise StakesError("use the result end to end as the approved plan says, then pass your record of where it "
                              "ran, the steps taken and what happened with --verification <file>")
        n = record["attempt"] + 1
        _commit_all(record["worktree"], f"stakes {run_id}: attempt {n}")
        git("tag", "-f", tag(record, n), cwd=record["worktree"])
        commit = _head(record["worktree"])

        packet = packet_dir(run_id, n)
        if packet.exists():
            shutil.rmtree(packet)
        packet.mkdir(parents=True)
        shutil.copyfile(brief_path(run_id), packet / "brief.md")
        state.write_json(packet / "rubric.json", rubric)
        diff = git("diff", "--binary", record["base"], commit, cwd=record["worktree"])
        state.atomic_write(packet / "diff.patch", diff + "\n")
        files = git("diff", "--name-status", record["base"], commit, cwd=record["worktree"])
        state.atomic_write(packet / "files.txt", files + "\n")
        if verification and verification.strip():
            state.atomic_write(packet / DOER_VERIFICATION, verification.strip() + "\n")
        state.write_json(packet / "meta.json", {"run": run_id, "attempt": n, "worktree": record["worktree"],
                                                "tag": tag(record, n), "commit": commit,
                                                "work_type": record["work_type"],
                                                "workflow_version": record.get("workflow_version", 1),
                                                "verification": record.get("verification")})

        def change(r: dict) -> None:
            r["pending"] = n
            state.remember_session(r, session)
        state.update_run(run_id, change)
        return {"attempt": n, "packet": str(packet), "tag": tag(record, n)}


def _restore(worktree: str, ref: str) -> None:
    """Put the worktree back exactly at `ref` (ignored files such as dependency folders are kept)."""
    git("reset", "--hard", "-q", ref, cwd=worktree)
    git("clean", "-fdq", cwd=worktree)


def _source_changes(worktree: str, commit: str) -> list[str]:
    """Tracked files a check changed, or a moved HEAD: either means it no longer checked the snapshot."""
    if _head(worktree) != commit:
        return ["HEAD moved off the attempt's commit"]
    return git("status", "--porcelain", "--untracked-files=no", cwd=worktree).splitlines()


def preflight_checks(run_id: str, session: str | None) -> dict:
    """Rehearse checks on an isolated base worktree without scoring the expected failures."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        _require_running(record)
        if not record.get("brief_hash") or record.get("pending") or record["attempt"]:
            raise StakesError("preflight requires a confirmed brief and no started attempts")
        verify_plan(record)
        rubric = rubrics.load(run_id)
        errors = rubrics.validate(rubric, record["work_type"],
                                  rubrics.acceptance_ids(brief_path(run_id).read_text(encoding="utf-8")),
                                  record.get("workflow_version") in (2, 3))
        if errors:
            raise ValueError("rubric fails validation:\n- " + "\n- ".join(errors))
        for criterion in rubric["criteria"]:
            if criterion["level"] in rubrics.CODE_LEVELS:
                try:
                    proctree.validate(criterion["check"])
                except ValueError as exc:
                    raise ValueError(f"criterion {criterion['id']}: {exc}") from exc

        with tempfile.TemporaryDirectory(prefix="stakes-preflight-") as temp:
            worktree = str(Path(temp) / "worktree")
            packet = Path(temp) / "packet"
            packet.mkdir()
            git("worktree", "add", "--detach", "-q", worktree, record["base"], cwd=record["repo_path"])
            try:
                env = {**os.environ, "STAKES_PACKET": str(packet), "STAKES_RUN": run_id}
                results = _execute_checks(rubric, worktree, record["base"], env)
            finally:
                git("worktree", "remove", "--force", worktree, cwd=record["repo_path"])
        def remember_preflight(r: dict) -> None:
            r["preflight_hash"] = rubrics.fingerprint(rubric, r["brief_hash"])
            state.remember_session(r, session)
        state.update_run(run_id, remember_preflight)
        return {"baseline": record["base"], "checks": results}


def _execute_checks(rubric: dict, worktree: str, commit: str, env: dict) -> list[dict]:
    results = []
    for c in rubric["criteria"]:
        if c["level"] not in rubrics.CODE_LEVELS:
            continue
        started = time.monotonic()
        try:
            exit_code, output = proctree.run(c["check"], worktree, env, c.get("timeout", CHECK_TIMEOUT_S))
            changed = _source_changes(worktree, commit)
        finally:
            _restore(worktree, commit)
        result = {"id": c["id"], "passed": exit_code == 0 and not changed, "exit": exit_code,
                  "output": output[-OUTPUT_TAIL:]}
        if exit_code is None:
            result["timed_out"] = True
        if changed:
            result["changed_source"] = changed[:20]
        result["seconds"] = round(time.monotonic() - started, 1)
        results.append(result)
    return results


def run_checks(run_id: str, session: str | None) -> dict:
    """Run every A/B check against the attempt's snapshot. This executes project code on the host.

    The worktree is restored to the snapshot after each check, so one check's side effects never
    reach the next check, the evaluator or the next attempt. A check that changes tracked files
    fails: whatever it passed on was not the snapshot being scored.
    """
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        _require_running(record)
        n = record.get("pending")
        if not n:
            raise StakesError("no attempt is waiting for checks; run attempt-done first")
        rubric = rubrics.verify_locked(record)
        commit = _snapshot(run_id, n)
        worktree = record["worktree"]
        _require_snapshot(record, n, {commit})
        packet = packet_dir(run_id, n)
        if record.get("workflow_version") == 3 and (packet / VERDICT).exists():
            raise StakesError("the evaluator has already reviewed this packet; checks cannot be rerun")
        env = {**os.environ, "STAKES_PACKET": str(packet), "STAKES_RUN": run_id}
        results = _execute_checks(rubric, worktree, commit, env)
        state.write_json(packet / "checks.json", results)
        state.update_run(run_id, lambda r: state.remember_session(r, session))
        return {"attempt": n, "checks": [{k: r[k] for k in ("id", "passed", "exit")} for r in results],
                "timed_out": [r["id"] for r in results if r.get("timed_out")],
                "changed_source": [r["id"] for r in results if r.get("changed_source")]}


def _valid_reviews(reviews: object) -> bool:
    return (isinstance(reviews, dict) and set(reviews) == set(CODING_REVIEW_ROLES)
            and all(isinstance(reviews[role], str) and reviews[role].strip() for role in CODING_REVIEW_ROLES))


def attach_reviews(run_id: str, reviews: dict, session: str | None) -> dict:
    """Attach independent specialist reports for the current coding snapshot."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        _require_running(record)
        n = record.get("pending")
        if record.get("workflow_version") != 3 or record["work_type"] != "code" or not n:
            raise StakesError("no reviewed coding attempt is waiting for specialist reports")
        rubrics.verify_locked(record)
        _require_snapshot(record, n, {_snapshot(run_id, n)})
        if not (packet_dir(run_id, n) / "checks.json").exists():
            raise StakesError("run the automated checks before attaching specialist reports")
        if (packet_dir(run_id, n) / VERDICT).exists():
            raise StakesError("the evaluator has already reviewed this packet; reports cannot be replaced")
        if not _valid_reviews(reviews):
            raise ValueError("specialist reports must contain nonempty text for: " + ", ".join(CODING_REVIEW_ROLES))
        path = packet_dir(run_id, n) / "peer-reviews.json"
        state.write_json(path, reviews)
        state.update_run(run_id, lambda r: state.remember_session(r, session))
        return {"attempt": n, "reports": str(path)}


def waiver_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "private" / "waiver.md"


def _reported_failure(record: dict) -> bool:
    n = record.get("pending")
    report = state.read_json(packet_dir(record["id"], n) / VERIFICATION, None) if n else None
    return isinstance(report, dict) and report.get("outcome") == "failed"


def present_waiver(run_id: str, user_words: str, session: str | None) -> dict:
    """Show the user's request to skip end-to-end verification and wait for them to confirm it.

    Only the user may waive verification, so it pauses for their reply like any approval. A failure
    the verifier already observed cannot be waived; it is fixed in the next attempt.
    """
    from brief import digest
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "waiver")
        if not record.get("verification"):
            raise StakesError("this run's plan does not include end-to-end verification")
        if not user_words.strip():
            raise ValueError("quote the user's own words")
        if _reported_failure(record):
            raise StakesError("the verifier found the result failing; fix it in the next attempt instead")
        state.atomic_write(waiver_path(run_id), user_words.strip() + "\n")

        def change(r: dict) -> None:
            state.wait_for_approval(r, "waiver", digest(user_words.strip() + "\n"))
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def waive_verification(run_id: str, session: str | None) -> dict:
    """Record the presented waiver after the user confirms it; it is shown with the verdict and handoff."""
    from brief import digest
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if state.pending_approval(record) != "waiver":
            raise ValueError("present the user's waiver with present-waiver and wait for their reply first")
        words = waiver_path(run_id).read_text(encoding="utf-8")
        if _reported_failure(record):
            raise StakesError("the verifier found the result failing; fix it in the next attempt instead")

        def change(r: dict) -> None:
            state.finish_approval(r, "waiver", digest(words), required=True)
            r["verification"] = {**r["verification"], "waived_by_user": words.strip()}
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def _verification(record: dict, n: int, verdict_file: Path) -> dict | None:
    """The independent verifier's validated report for attempt n, or None when not required.

    A blocked verification is not an attempt failure: the environment, access or credentials it
    needed must be resolved with the user first, like any tool failure. A failure the verifier
    observed still counts after a waiver.
    """
    if not record.get("verification"):
        return None
    path = packet_dir(record["id"], n) / VERIFICATION
    report = state.read_json(path, None)
    if not state.verification_required(record) and not (isinstance(report, dict)
                                                         and report.get("outcome") == "failed"):
        return None
    if report is None:
        raise StakesError("the independent verifier has not written its report; run the verifier agent")
    if not isinstance(report, dict) or isinstance(report.get("attempt"), bool) or report.get("attempt") != n:
        raise ValueError(f"{VERIFICATION} must be an object for attempt {n}")
    if report.get("outcome") not in VERIFICATION_OUTCOMES:
        raise ValueError(f"{VERIFICATION}: outcome must be one of {', '.join(VERIFICATION_OUTCOMES)}")
    for key in ("environment", "summary"):
        if not isinstance(report.get(key), str) or not report[key].strip():
            raise ValueError(f"{VERIFICATION}: {key} must describe what the verifier did")
    if report["outcome"] == "blocked":
        raise StakesError(f"the verifier could not use the result: {report['summary']} Pause and resolve this with "
                          "the user, then rerun the verifier; only the user can waive verification")
    scenarios = report.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios or not all(
            isinstance(s, dict) and isinstance(s.get("passed"), bool)
            and all(isinstance(s.get(k), str) and s[k].strip() for k in ("goal", "steps", "observed"))
            for s in scenarios):
        raise ValueError(f"{VERIFICATION}: scenarios must list each goal, the steps taken, what was observed "
                         "and whether it passed")
    if (report["outcome"] == "passed") != all(s["passed"] for s in scenarios):
        raise ValueError(f"{VERIFICATION}: outcome contradicts its scenarios")
    if verdict_file.stat().st_mtime < path.stat().st_mtime:
        raise StakesError("the verifier's report is newer than the evaluator's verdict; rerun the evaluator")
    return report


def _int_score(value, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= SCALE_MAX:
        raise ValueError(f"{where}: score must be an integer 0-{SCALE_MAX}")
    return value


def record_assessment(run_id: str, criterion: str, score_value: int, evidence: str,
                      session: str | None) -> dict:
    """Record the user's assessment of an unautomatable criterion for this snapshot."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        _require_running(record)
        n = record.get("pending")
        if record.get("workflow_version") != 2 or not n:
            raise StakesError("no new-workflow attempt is waiting for human assessment")
        rubric = rubrics.verify_locked(record)
        _require_snapshot(record, n, {_snapshot(run_id, n)})
        if not (packet_dir(run_id, n) / "checks.json").exists():
            raise StakesError("run the automated checks before recording assessments")
        if not any(c["id"] == criterion and c["level"] == "H" for c in rubric["criteria"]):
            raise ValueError(f"{criterion}: not a human-assessed criterion")
        _int_score(score_value, criterion)
        if not evidence.strip():
            raise ValueError("human assessment needs evidence or a reason")
        path = packet_dir(run_id, n) / "human-assessments.json"
        assessments = state.read_json(path, {})
        assessments[criterion] = {"score": score_value, "evidence": evidence.strip()}
        state.write_json(path, assessments)
        state.update_run(run_id, lambda r: state.remember_session(r, session))
        return {"attempt": n, "criterion": criterion, **assessments[criterion]}


def evaluate_measured(rubric: dict, checks: list[dict], assessments: dict) -> dict:
    """Score only automated checks and explicit human assessments, never model judgment."""
    by_check = {c["id"]: c for c in checks}
    rows, missing = [], []
    for c in rubric["criteria"]:
        if c["level"] in rubrics.CODE_LEVELS:
            if c["id"] not in by_check:
                raise ValueError(f"no check result for {c['id']}; run run-checks")
            value, source = (7 if by_check[c["id"]]["passed"] else 0), "code"
        elif c["level"] == "H":
            assessment = assessments.get(c["id"])
            if assessment is None:
                value, source = None, "unassessed"
                missing.append(c["id"])
            else:
                value = _int_score(assessment.get("score"), c["id"])
                if not str(assessment.get("evidence", "")).strip():
                    raise ValueError(f"{c['id']}: human assessment needs evidence")
                source = "human"
        else:
            raise ValueError(f"{c['id']}: LLM-judged criteria are not supported for new runs")
        rows.append({"id": c["id"], "level": c["level"], "weight": c["weight"],
                     "score": value, "source": source})
    failed_checks = [r for r in rows if r["source"] == "code" and r["score"] == 0]
    if missing and not failed_checks:
        raise ValueError("human assessment required before scoring: " + ", ".join(missing))
    weight = sum(r["weight"] for r in rows)
    overall = sum(r["weight"] * (r["score"] or 0) for r in rows) / weight / SCALE_MAX
    code = [r for r in rows if r["source"] == "code"]
    code_score = (sum(r["weight"] * r["score"] for r in code) / sum(r["weight"] for r in code)
                  if code else None)
    return {"criteria": rows, "findings": [], "blocking_findings": len(failed_checks),
            "notes": [], "overall": round(overall, 4), "reward": round(overall, 4),
            "gate": 0, "code_score": None if code_score is None else round(code_score, 2),
            "judged_score": None, "human_assessments": assessments, "unassessed": missing,
            "retained": not missing and not failed_checks and all(r["score"] >= 6 for r in rows)}


def evaluate_reviewed(rubric: dict, checks: list[dict], verdict: dict, brief_text: str) -> dict:
    """Combine check results with material, evidence-backed findings from the independent reviewer."""
    if not isinstance(verdict.get("summary"), str) or not verdict["summary"].strip():
        raise ValueError("reviewer verdict needs a summary")
    reviewed = verdict.get("reviewed_criteria")
    ids = {c["id"] for c in rubric["criteria"]}
    if (not isinstance(reviewed, list) or not all(isinstance(item, str) for item in reviewed)
            or len(reviewed) != len(ids) or set(reviewed) != ids):
        raise ValueError("reviewer verdict must identify every rubric criterion reviewed")
    advisory = verdict.get("advisory_scores")
    human_ids = {c["id"] for c in rubric["criteria"] if c["level"] == "H"}
    if not isinstance(advisory, dict) or set(advisory) != human_ids:
        raise ValueError("reviewer verdict needs advisory scores for every H criterion")
    for cid, item in advisory.items():
        if not isinstance(item, dict) or not isinstance(item.get("reason"), str) or not item["reason"].strip():
            raise ValueError(f"{cid}: advisory score needs a reason")
        if "score" not in item:
            raise ValueError(f"{cid}: advisory score must be 0-7 or null for insufficient evidence")
        if item["score"] is not None:
            _int_score(item["score"], cid)
    by_check = {c["id"]: c for c in checks}
    rows, unmeasured = [], []
    for c in rubric["criteria"]:
        if c["level"] in rubrics.CODE_LEVELS:
            if c["id"] not in by_check:
                raise ValueError(f"no check result for {c['id']}; run run-checks")
            value, source = (7 if by_check[c["id"]]["passed"] else 0), "code"
        elif c["level"] == "H":
            value, source = None, "unmeasured"
            unmeasured.append(c["id"])
        else:
            raise ValueError(f"{c['id']}: unsupported criterion in reviewed workflow")
        rows.append({"id": c["id"], "level": c["level"], "weight": c["weight"],
                     "score": value, "source": source})
    valid_goals = set(rubrics.acceptance_ids(brief_text)) | {c["id"] for c in rubric["criteria"]}
    findings = verdict.get("findings")
    if not isinstance(findings, list):
        raise ValueError("reviewer verdict must contain a findings array")
    classified = []
    for f in findings:
        if not isinstance(f, dict):
            raise ValueError("each reviewer finding must be an object")
        kind = f.get("kind")
        if kind not in ("concrete", "subjective", "disputed", "nit"):
            raise ValueError("finding kind must be concrete, subjective, disputed or nit")
        severity = _int_score(f.get("severity"), "finding severity")
        if not isinstance(f.get("text"), str) or not f["text"].strip():
            raise ValueError("finding needs a description")
        goal = f.get("goal")
        proof = f.get("proof")
        impact = f.get("impact")
        blocking = (kind == "concrete" and severity > NIT_SEVERITY and isinstance(goal, str)
                    and goal in valid_goals and isinstance(proof, str) and bool(proof.strip())
                    and isinstance(impact, str) and bool(impact.strip()))
        classified.append({**f, "blocking": blocking, "counted_severity": severity if blocking else 0})
    failed = [r for r in rows if r["source"] == "code" and r["score"] == 0]
    blocked = [f for f in classified if f["blocking"]]
    code = [r for r in rows if r["source"] == "code"]
    code_score = (sum(r["weight"] * r["score"] for r in code) / sum(r["weight"] for r in code)
                  if code else None)
    overall = None if code_score is None else round(code_score / SCALE_MAX, 4)
    reward = round((overall if overall is not None else 0.0)
                   - sum(f["counted_severity"] / SCALE_MAX for f in blocked), 4)
    return {"criteria": rows, "findings": classified, "blocking_findings": len(blocked),
            "notes": [], "overall": overall, "reward": reward,
            "gate": 0, "code_score": None if code_score is None else round(code_score, 2),
            "judged_score": None, "advisory_scores": advisory, "unassessed": unmeasured,
            "retained": not failed and not blocked}


def evaluate(rubric: dict, checks: list[dict], verdict: dict) -> dict:
    """Pure scoring: combine code check results with the evaluator's judged scores and findings."""
    by_check = {c["id"]: c for c in checks}
    judged = verdict.get("scores") or {}
    notes, rows, gate = [], [], 0
    for c in rubric["criteria"]:
        if c["level"] in rubrics.CODE_LEVELS:
            result = by_check.get(c["id"])
            if result is None:
                raise ValueError(f"no check result for {c['id']}; run run-checks")
            score, source = (SCALE_MAX if result["passed"] else 0), "code"
            if not result["passed"] and c.get("gate"):
                gate = max(gate, GATE_COST[c["gate"]])
            if c["id"] in judged:
                notes.append(f"{c['id']}: judged score ignored; code decides A/B criteria")
        else:
            entry = judged.get(c["id"])
            if entry is None:
                score, source = 0, "unreviewed"
                notes.append(f"{c['id']}: not reviewed, scored 0")
            else:
                score, source = _int_score(entry.get("score"), c["id"]), "judge"
                if c["level"] == "C" and score < JUDGED_PROOF_BELOW and not str(entry.get("proof", "")).strip():
                    raise ValueError(f"{c['id']} is level C: a score below {JUDGED_PROOF_BELOW} needs 'proof'")
        rows.append({"id": c["id"], "level": c["level"], "weight": c["weight"], "score": score, "source": source})

    findings = []
    for f in verdict.get("findings") or []:
        severity = _int_score(f.get("severity"), "finding severity")
        counted = severity if severity < PROOF_SEVERITY or str(f.get("proof", "")).strip() else NIT_SEVERITY
        findings.append({**f, "counted_severity": counted})
    blocking = [f for f in findings if f["counted_severity"] > NIT_SEVERITY]

    def mean(subset: list[dict]) -> float | None:
        total = sum(r["weight"] for r in subset)
        return sum(r["weight"] * r["score"] for r in subset) / total / SCALE_MAX if total else None

    overall = mean(rows)
    floor = min(r["score"] for r in rows) / SCALE_MAX
    reward = min(overall - RETAIN_THRESHOLD, floor - METRIC_FLOOR) - gate
    code = mean([r for r in rows if r["level"] in rubrics.CODE_LEVELS])
    judge = mean([r for r in rows if r["level"] not in rubrics.CODE_LEVELS])
    return {
        "criteria": rows, "findings": findings, "blocking_findings": len(blocking), "notes": notes,
        "overall": round(overall, 4), "reward": round(reward, 4), "gate": gate,
        "code_score": None if code is None else round(code * SCALE_MAX, 2),
        "judged_score": None if judge is None else round(judge * SCALE_MAX, 2),
        "retained": gate == 0 and reward >= 0 and not blocking,
    }


def rank(result: dict) -> list:
    """Order attempts: retained first, then reward, then less open blocking severity.

    The last key keeps a genuine fix when rewards tie (for example an all-code rubric that every
    attempt passes while the evaluator's serious findings differ).
    """
    severity = sum(f["counted_severity"] for f in result["findings"] if f["counted_severity"] > NIT_SEVERITY)
    return [int(result["retained"]), result["reward"], -severity]


def score(run_id: str, session: str | None) -> dict:
    """Score the evaluator's verdict.json in the pending attempt's packet and decide the outcome."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        _require_running(record)
        n = record.get("pending")
        if not n:
            raise StakesError("no attempt is waiting for a verdict")
        rubric = rubrics.verify_locked(record)
        verdict = {}
        if record.get("workflow_version") != 2:
            verdict_file = packet_dir(run_id, n) / VERDICT
            if not verdict_file.exists():
                raise StakesError(f"the evaluator has not written {verdict_file}")
            try:
                verdict = json.loads(verdict_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{verdict_file} is not valid JSON: {exc}") from exc
            if not isinstance(verdict, dict):
                raise ValueError("the evaluator verdict must be a JSON object")
            if isinstance(verdict.get("attempt"), bool) or verdict.get("attempt") != n:
                raise ValueError(f"verdict is for attempt {verdict.get('attempt')}, expected {n}")
        checks = state.read_json(packet_dir(run_id, n) / "checks.json", None)
        if checks is None and any(c["level"] in rubrics.CODE_LEVELS for c in rubric["criteria"]):
            raise StakesError("checks have not run for this attempt; run run-checks")
        if record.get("workflow_version") == 2:
            if checks is None:
                raise StakesError("checks have not run for this attempt; run run-checks")
            assessments = state.read_json(packet_dir(run_id, n) / "human-assessments.json", {})
            result = evaluate_measured(rubric, checks, assessments)
        elif record.get("workflow_version") == 3:
            if checks is None:
                raise StakesError("checks have not run for this attempt; run run-checks")
            if record["work_type"] == "code":
                reviews = state.read_json(packet_dir(run_id, n) / "peer-reviews.json", None)
                if not _valid_reviews(reviews):
                    raise StakesError("independent specialist reports are missing; run attach-reviews")
            result = evaluate_reviewed(rubric, checks, verdict, brief_path(run_id).read_text(encoding="utf-8"))
            report = _verification(record, n, verdict_file)
            if report is not None:
                result["verification"] = {k: report[k] for k in ("outcome", "environment", "summary")}
                result["retained"] = result["retained"] and report["outcome"] == "passed"
            elif record.get("verification"):
                result["verification"] = {"waived_by_user": record["verification"]["waived_by_user"]}
        else:
            result = evaluate(rubric, checks or [], verdict)

        best, best_rank = record.get("best_attempt"), record.get("best_rank")
        if best is None or rank(result) >= best_rank:  # a tie goes to the newer, cumulative attempt
            best, best_rank = n, rank(result)
        # A rerun after a crash between the reset and the registry update finds the best tag checked out.
        allowed = {_snapshot(run_id, n)} | ({_snapshot(run_id, best)} if best != n else set())
        _require_snapshot(record, n, allowed)
        if result["gate"] >= GATE_COST["instant"]:
            decision = "fired"
        elif result["retained"]:
            decision = "retained"
        elif n < record["max_attempts"]:
            decision = "continue"
        else:
            decision = "fired"
        if best != n:
            _restore(record["worktree"], tag(record, best))

        result.update({"attempt": n, "decision": decision, "best_attempt": best, "tag": tag(record, n),
                       "evaluator_summary": verdict.get("summary", "")})
        state.write_json(state.run_dir(run_id) / "verdicts" / f"attempt-{n}.json", result)

        def change(r: dict) -> None:
            r.update({"attempt": n, "pending": None, "best_attempt": best, "best_rank": best_rank,
                      "last_decision": decision})
            if decision != "continue":
                r["status"] = decision
            state.remember_session(r, session)
        state.update_run(run_id, change)
        return result