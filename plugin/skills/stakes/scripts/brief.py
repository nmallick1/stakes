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
CURRENT_BEHAVIOR = "Current behavior:"
END_TO_END = "End-to-end verification:"
WAIVED = "Waived by user:"
# What a doer might write to excuse itself; only the user can waive end-to-end verification.
EXCUSE = re.compile(r"(?:none|n/?a|tbd|todo|not\s+(?:feasible|possible|applicable|needed|required)"
                    r"|skip(?:ped)?|unknown|later|out of scope)\b", re.I)


def labelled(lines: list[str], label: str) -> str | None:
    """The text after `label` on the first line that starts with it.

    A list marker and Markdown emphasis around the label (`**Label:**`, `**Label**:`) are allowed.
    """
    emphasis = r"(?:\*\*|__|\*|_)?"
    name = re.escape(label.rstrip(":"))
    for line in lines:
        m = re.match(rf"\s*(?:[-*+]\s+)?{emphasis}{name}{emphasis}\s*:\s*{emphasis}\s*(\S.*?)\s*$", line, re.I)
        if m:
            return m.group(1)
    return None


def plan_verification(text: str) -> dict:
    """How the approved plan verifies the result end to end, or the user's own words waiving it."""
    value = labelled(sections(text).get("evidence and verification", []), END_TO_END) or ""
    waiver = re.match(rf"{re.escape(WAIVED)}\s*(\S.*)$", value, re.I)
    return {"plan": None if waiver else value, "waived_by_user": waiver.group(1) if waiver else None}


def _evidence_errors(parts: dict[str, list[str]]) -> list[str]:
    lines = parts.get("evidence and verification", [])
    errors = []
    for label in (CURRENT_BEHAVIOR, END_TO_END):
        value = labelled(lines, label)
        if value is None:
            errors.append(f"plan needs a ## Evidence and Verification section with a '{label}' line")
        elif label == END_TO_END and value.casefold().startswith(WAIVED.casefold()):
            if not value[len(WAIVED):].strip():
                errors.append(f"'{WAIVED}' must quote the user's own words")
        elif EXCUSE.match(value):
            errors.append(f"'{label}' must say what was examined or how the result will be used; only the "
                          f"user can waive end-to-end verification ('{WAIVED} <their words>')")
    return errors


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
        lower = line.lower()
        if "(blocking)" in lower and "answer:" not in lower and "default:" not in lower:
            errors.append(f"blocking question without an 'Answer:' or a proposed 'Default:': {line.strip()}")
    return errors


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def brief_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "brief.md"


def plan_path(run_id: str) -> Path:
    return state.run_dir(run_id) / "private" / "plan.md"




PLAN_SECTIONS = ("Summary", "Risks and Changes Ahead", "Decisions Made for You", "Detailed Plan", "Commands",
                 "Independent Review")
COMMAND_SCOPE_NOTE = ("More commands may be needed as the work proceeds. Approving this plan also approves "
                      "running commands within the scope of this work. Stakes still never pushes, merges or "
                      "opens a pull request.")


def plan_errors(text: str) -> list[str]:
    """What the plan is missing before it can be shown for approval."""
    parts = sections(text)
    errors = [f"plan needs a nonempty ## {name} section" for name in PLAN_SECTIONS
              if not any(line.strip() for line in parts.get(name.lower(), []))]
    review = " ".join(line.strip() for line in parts.get("independent review", []) if line.strip())
    review = re.sub(r"^[-*+]\s+", "", review).strip("*_` ")
    if re.fullmatch(r"(?:pending(?: (?:independent )?review)?|tbd|todo|not yet reviewed)[.!]?", review, re.I):
        errors.append("complete ## Independent Review before presenting the plan")
    scope = parts.get("scope changes", [])
    missing = [label for label in SCOPE_LABELS if labelled(scope, label) is None]
    if missing:
        errors.append("plan needs a ## Scope Changes section listing "
                      + " and ".join(f"'{label}'" for label in missing) + " (write 'None' when empty)")
    return errors + _evidence_errors(parts)


def _approved_brief(record: dict) -> str:
    """The brief's text, which must be the one shown with the approved rubric."""
    text = brief_path(record["id"]).read_text(encoding="utf-8")
    if not record.get("brief_hash"):
        raise ValueError("present the rubric and brief first")
    if digest(text) != record["brief_hash"]:
        raise ValueError("the brief changed after the rubric was approved; present the rubric and brief again")
    return text


def _plan_data(record: dict) -> tuple[str, str]:
    import rubric as rubrics
    run_id = record["id"]
    _approved_brief(record)
    rubric = rubrics.load(run_id)
    approved = rubrics.approval_fingerprint(rubric, record["brief_hash"])
    if record.get("rubric_approval_hash") != approved:
        raise ValueError("get the current rubric approved before presenting the plan")
    if not record.get("pending") and not record["attempt"] and Path(record["worktree"]).exists():
        if (git("rev-parse", "HEAD", cwd=record["worktree"]) != record["base"]
                or git("status", "--porcelain", cwd=record["worktree"])):
            raise ValueError("the worktree changed before plan approval; approve the plan before implementation")
    text = plan_path(run_id).read_text(encoding="utf-8")
    errors = plan_errors(text)
    if errors:
        raise ValueError("\n".join(errors))
    return digest(text), approved


def plan_presentation_fingerprint(record: dict) -> str:
    import rubric as rubrics
    return digest(plan_path(record["id"]).read_text(encoding="utf-8")) + ":" + rubrics.approval_fingerprint(
        rubrics.load(record["id"]), record["brief_hash"])


def present_plan(run_id: str, session: str | None) -> dict:
    """Record which plan is shown for approval; its reply also covers running commands in scope."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        state.require_presentable(record, "plan")
        if record.get("pending") or record["attempt"]:
            raise ValueError("attempts have started; a changed approach requires a new run")
        new, approved = _plan_data(record)

        def change(r: dict) -> None:
            r["plan_hash"] = r["approved_rubric_hash"] = None
            r["rubric_hash"] = r["preflight_hash"] = None
            state.wait_for_approval(r, "plan", new + ":" + approved)
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def confirm_plan(run_id: str, session: str | None) -> dict:
    """Freeze the independently reviewed plan, with its permission to run commands, after the user approves it."""
    with state.run_operation(run_id):
        record = state.get_run(run_id)
        if record.get("pending") or record["attempt"]:
            raise ValueError("attempts have started; a changed approach requires a new run")
        new, approved = _plan_data(record)

        def change(r: dict) -> None:
            state.finish_approval(r, "plan", new + ":" + approved)
            r["plan_hash"] = new
            r["approved_rubric_hash"] = approved
            r["commands_approved"] = True
            r["verification"] = plan_verification(plan_path(run_id).read_text(encoding="utf-8"))
            state.remember_session(r, session)
        return state.update_run(run_id, change)


def verify_plan(record: dict) -> None:
    """Fail unless the brief, rubric criteria and plan are exactly as the user approved them."""
    import rubric as rubrics
    _approved_brief(record)
    if not record.get("plan_hash") or digest(plan_path(record["id"]).read_text(encoding="utf-8")) != record["plan_hash"]:
        raise ValueError("the plan is not approved or changed after approval; present it again")
    if record.get("approved_rubric_hash") != rubrics.approval_fingerprint(rubrics.load(record["id"]), record["brief_hash"]):
        raise ValueError("the rubric's criteria changed after approval; present the rubric again")
