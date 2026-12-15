"""Remind the current session about its pending Stakes approval on the next user prompt."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "stakes" / "scripts"))

import state  # noqa: E402


def context(payload: dict) -> str | None:
    if any(payload.get(k) for k in ("agent_id", "agentId", "agent_type", "agentType",
                                    "parent_agent_id", "parentAgentId")):
        return None
    session = payload.get("session_id") or payload.get("sessionId")
    if not isinstance(session, str) or not session:
        return None
    pending = []
    for r in state.load_registry().values():
        if not (isinstance(r, dict) and isinstance(r.get("id"), str)
                and re.fullmatch(r"[0-9a-f]{6}", r["id"]) and r.get("status") == "paused"
                and isinstance(r.get("sessions"), list) and session in r["sessions"]):
            continue
        stage = state.pending_approval(r)
        if not stage or r.get("reason") != state.WAITING_APPROVAL[stage]:
            stage = "paused"
        pending.append((r["id"], stage))
    pending.sort()
    if not pending:
        return None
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
