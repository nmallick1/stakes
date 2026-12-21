"""Requirements brief: the structural checks code can make, and confirmation by hash.

Format (Markdown):
    ## Requirements           - R-1: <one ask from the raw input> -> AC-1, AC-2
    ## Acceptance criteria    - AC-1: <condition>. Verify: <how it is tested or checked>
                              - AC-4 (added): <what a senior engineer would add>. Verify: <...>
    ## Open questions         - (blocking) <question>   ...answered with:  Answer: <answer>
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import state
from runs import git

SECTIONS = ("Goal", "Users", "Deliverable", "Requirements", "Acceptance criteria", "Quality bar",
            "Constraints", "Assumptions", "Open questions")
# Words that hide an untestable condition unless the criterion also gives a number.
VAGUE = ("fast", "quick", "robust", "scalable", "user-friendly", "intuitive", "seamless", "easy",
         "efficient", "performant", "reliable", "secure", "clean", "simple", "good", "nice",
         "appropriate", "reasonable", "properly", "as needed", "etc")
REQ = re.compile(r"^\s*[-*]\s*R-(\d+)\s*:\s*(.+?)\s*->\s*(.*)$")
AC = re.compile(r"^\s*[-*]\s*AC-(\d+)(\s*\(added\))?\s*:\s*(.+)$", re.I)
SCOPE_LABELS = ("Beyond the request:", "Not delivered:")


def sections(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            current = heading.group(1).strip().lower()
            found[current] = []
        elif current is not None:
            found[current].append(line)
    return found


def acceptance_ids(text: str) -> list[str]:
    return [f"AC-{m.group(1)}" for line in sections(text).get("acceptance criteria", [])
            if (m := AC.match(line))]


def check(text: str) -> list[str]:
    errors: list[str] = []
    parts = sections(text)
    for name in SECTIONS:
        if name.lower() not in parts:
            errors.append(f"missing section: ## {name}")
        elif not any(line.strip() for line in parts[name.lower()]):
            errors.append(f"empty section: ## {name}")

    acs: dict[str, str] = {}
    for line in parts.get("acceptance criteria", []):
        if not line.strip():
            continue
        m = AC.match(line)
        if not m:
            errors.append(f"acceptance criterion not in '- AC-n: ... Verify: ...' form: {line.strip()}")
            continue
        ac_id, body = f"AC-{m.group(1)}", m.group(3)
        if ac_id in acs:
            errors.append(f"duplicate {ac_id}")
        acs[ac_id] = body
        condition, sep, verify = body.partition("Verify:")
        if not sep or not verify.strip():
            errors.append(f"{ac_id} has no 'Verify:' saying how it is checked")
        vague = [w for w in VAGUE if re.search(rf"\b{re.escape(w)}\b", condition, re.I)]
        if vague and not re.search(r"\d", condition):
            errors.append(f"{ac_id} uses vague terms without a measurable number: {', '.join(vague)}")
    if not acs:
        errors.append("no acceptance criteria")

    reqs = 0
    for line in parts.get("requirements", []):
        if not line.strip():
            continue
        m = REQ.match(line)
        if not m:
            errors.append(f"requirement not in '- R-n: <ask> -> AC-x, AC-y' form: {line.strip()}")
            continue
        reqs += 1
        targets = re.findall(r"AC-\d+", m.group(3))
        if not targets:
            errors.append(f"R-{m.group(1)} maps to no acceptance criterion; nothing asked for may be dropped")
        errors += [f"R-{m.group(1)} maps to unknown {t}" for t in targets if t not in acs]
    if not reqs:
        errors.append("no requirements: every ask in the raw input must be listed as R-n")

    for line in parts.get("open questions", []):
        if "(blocking)" in line.lower() and "answer:" not in line.lower():
            errors.append(f"unanswered blocking question: {line.strip()}")
    return errors


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def brief_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "brief.md"


def present(run_id: str, session: str | None) -> dict:
    """Record which version of a brief is being presented for confirmation."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "brief")
        if record["attempt"] or record.get("pending"):
            raise ValueError("attempts have started; a changed brief needs a new run")
        text = brief_path(run_id).read_text(encoding="utf-8")
        errors = check(text)
        if errors:
            raise ValueError("brief fails its checks:\n- " + "\n- ".join(errors))
        value = digest(text)
        def change(r: dict) -> None:
            r["brief_hash"] = None
            state.wait_for_approval(r, "brief", value)
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def confirm(run_id: str, session: str | None) -> dict:
    """Record the human-confirmed brief. Changing it later invalidates the rubric lock."""
    with state.run_operation(run_id):
        text = brief_path(run_id).read_text(encoding="utf-8")
        errors = check(text)
        if errors:
            raise ValueError("brief fails its checks:\n- " + "\n- ".join(errors))

        def change(r: dict) -> None:
            new = digest(text)
            state.finish_approval(r, "brief", new, required=bool(r.get("intake")))
            if r.get("brief_hash") != new and (r["attempt"] > 0 or r.get("pending")):
                raise ValueError("attempts have started; a changed brief needs a new run")
            if r.get("brief_hash") != new:
                r["rubric_hash"] = None
                r["plan_hash"] = None
                r["approved_rubric_hash"] = None
                r["rubric_approval_hash"] = None
            r["brief_hash"] = new
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def plan_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "private" / "plan.md"


def _plan_data(record: dict) -> tuple[str, str]:
    import rubric as rubrics
    run_id = record["id"]
    if not record.get("brief_hash") or digest(brief_path(run_id).read_text(encoding="utf-8")) != record["brief_hash"]:
        raise ValueError("confirm the current brief before approving the plan")
    if (not record.get("pending") and not record["attempt"]
            and (record.get("workflow_version") != 3 or Path(record["worktree"]).exists())):
        if (git("rev-parse", "HEAD", cwd=record["worktree"]) != record["base"]
                or git("status", "--porcelain", cwd=record["worktree"])):
            raise ValueError("the worktree changed before plan approval; approve the plan before implementation")
    text = plan_path(run_id).read_text(encoding="utf-8")
    parts = sections(text)
    for heading in ("summary", "detailed plan", "independent review"):
        if not any(line.strip() for line in parts.get(heading, [])):
            raise ValueError(f"plan needs a nonempty ## {heading.title()} section")
    if not record.get("pending") and not record["attempt"]:
        scope = parts.get("scope changes", [])
        missing = [label for label in SCOPE_LABELS
                   if not any(re.match(rf"\s*(?:[-*]\s+)?{re.escape(label)}\s*\S", line, re.I) for line in scope)]
        if missing:
            raise ValueError("plan needs a ## Scope Changes section listing "
                             + " and ".join(f"'{label}'" for label in missing) + " (write 'None' when empty)")
    rubric = rubrics.load(run_id)
    errors = rubrics.validate(rubric, record["work_type"], acceptance_ids(brief_path(run_id).read_text(encoding="utf-8")),
                              human_assessment=True)
    if errors:
        raise ValueError("rubric fails validation:\n- " + "\n- ".join(errors))
    rubric_hash = rubrics.fingerprint(rubric, record["brief_hash"])
    if record.get("workflow_version") == 3 and record.get("rubric_approval_hash") != rubric_hash:
        raise ValueError("approve the current rubric before approving the plan")
    return digest(text), rubric_hash


def plan_presentation_fingerprint(record: dict) -> str:
    import rubric as rubrics
    return digest(plan_path(record["id"]).read_text(encoding="utf-8")) + ":" + rubrics.fingerprint(
        rubrics.load(record["id"]), record["brief_hash"])


def present_plan(run_id: str, session: str | None) -> dict:
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "plan")
        if record.get("pending") or record["attempt"]:
            raise ValueError("attempts have started; a changed approach requires a new run")
        new, rubric_hash = _plan_data(record)
        def change(r: dict) -> None:
            r["plan_hash"] = r["approved_rubric_hash"] = None
            r["rubric_hash"] = r["preflight_hash"] = None
            state.wait_for_approval(r, "plan", new + ":" + rubric_hash)
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def confirm_plan(run_id: str, session: str | None) -> dict:
    """Freeze the independently reviewed plan after the human has approved it."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        new, rubric_hash = _plan_data(record)
        if (record.get("pending") or record["attempt"]) and (
                record.get("plan_hash") != new or record.get("approved_rubric_hash") != rubric_hash):
            raise ValueError("attempts have started; a changed approach requires a new run")
        def change(r: dict) -> None:
            state.finish_approval(r, "plan", new + ":" + rubric_hash,
                                  required=bool(r.get("intake") and not r.get("attempt") and not r.get("pending")))
            if r.get("plan_hash") != new or r.get("approved_rubric_hash") != rubric_hash:
                r["rubric_hash"] = None
                r["preflight_hash"] = None
            r["plan_hash"] = new
            r["approved_rubric_hash"] = rubric_hash
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def verify_plan(record: dict) -> None:
    if record.get("workflow_version") not in (2, 3):
        return
    import rubric as rubrics
    if not record.get("brief_hash") or digest(brief_path(record["id"]).read_text(encoding="utf-8")) != record["brief_hash"]:
        raise ValueError("confirmed brief changed; reconfirm it before work")
    if not record.get("plan_hash") or digest(plan_path(record["id"]).read_text(encoding="utf-8")) != record["plan_hash"]:
        raise ValueError("plan is not approved or changed after approval; reconfirm it before work")
    if record.get("approved_rubric_hash") != rubrics.fingerprint(rubrics.load(record["id"]), record["brief_hash"]):
        raise ValueError("rubric changed after approval; reconfirm the plan before work")
