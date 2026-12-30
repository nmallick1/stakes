"""Remind the current session about its pending Stakes approval, or a run it just finished, on the next prompt."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "stakes" / "scripts"))

import state  # noqa: E402

FINISHED = ("retained", "fired")
FEEDBACK_WINDOW = timedelta(days=3)


def _when(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _finished_here_recently(record: dict, session: str) -> datetime | None:
    """When the run finished, if it finished in this session within the feedback window."""
    if record.get("status") not in FINISHED or record.get("finished_session") != session:
        return None
    when = _when(record.get("finished_at"))
    return when if when and timedelta(0) <= datetime.now(timezone.utc) - when <= FEEDBACK_WINDOW else None


def _feedback_note(run_id: str) -> str:
    return (f"Stakes run {run_id} finished in this session. If this message gives feedback on its result "
            "or on how such work should be done next time (a correction, a preference, something it got "
            f"wrong), follow the stakes skill's Feedback section for run {run_id}: propose the lesson or "
            "the change to an earlier lesson, and save only after the user agrees. Offer once per piece of "
            "feedback and not again after the user declines. Otherwise ignore this note.")


def context(payload: dict) -> str | None:
    if any(payload.get(k) for k in ("agent_id", "agentId", "agent_type", "agentType",
                                    "parent_agent_id", "parentAgentId")):
        return None
    session = payload.get("session_id") or payload.get("sessionId")
    if not isinstance(session, str) or not session:
        return None
    pending = []
    finished = []
    active = False
    for r in state.load_registry().values():
        if not (isinstance(r, dict) and isinstance(r.get("id"), str)
                and re.fullmatch(r"[0-9a-f]{6}", r["id"])
                and isinstance(r.get("sessions"), list) and session in r["sessions"]):
            continue
        if r.get("status") != "paused":
            active = active or r.get("status") == "in_progress"
            if when := _finished_here_recently(r, session):
                finished.append((when, r["id"]))
            continue
        stage = state.pending_approval(r)
        if not stage or r.get("reason") != state.WAITING_APPROVAL[stage]:
            stage = "paused"
        pending.append((r["id"], stage, _when(r.get("updated"))))
    newest_finish = max(finished)[0] if finished else None
    # a run paused for some other reason, and left before a later run finished, doesn't hide that run's note
    pending = sorted((run_id, stage) for run_id, stage, updated in pending
                     if stage != "paused" or not newest_finish or not updated or updated > newest_finish)
    if not pending:
        prompt = payload.get("prompt")
        if active or not finished or (isinstance(prompt, str) and prompt.lstrip().startswith("/")):
            return None
        return _feedback_note(max(finished)[1])
    if len(pending) > 1:
        return ("This session has multiple Stakes requests awaiting a response: "
                + ", ".join(f"{run_id} ({stage})" for run_id, stage in pending)
                + ". Do not assume which run this message concerns; "
                "use the conversation or clarify in a normal reply, not a question tool. "
                "An unrelated message or new /stakes request is not approval.")
    run_id, stage = pending[0]
    description = "is paused" if stage == "paused" else f"has a {stage} awaiting a response"
    return (f"Stakes run {run_id} {description} in this session. "
            "If this message concerns it, follow the stakes skill's pending user response instructions "
            "and use the run ID; interpret the message in context, never as automatic approval. "
            "Ask any follow-up in a normal reply, not a question tool. "
            "An unrelated message or a new /stakes request is not approval.")


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        message = context(payload)
        if message:
            print(json.dumps({"additionalContext": message, "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": message}}))
    except Exception:  # noqa: BLE001 - a reminder must never block user input
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
