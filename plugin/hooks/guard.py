"""stakes guard: a pre-tool-use hook for Copilot CLI and Claude Code.

It denies, during an active stakes run:
  - publishing: git push, PR/repo/release/issue writes through gh or GitHub MCP tools;
  - the evaluator using any path outside its pending attempt's packet and its run's worktree (a
    search with no path counts as its working directory), using the shell, or writing anything but
    that packet's verdict.json. It is tied to exactly one run; if that is ambiguous it gets nothing;
  - anyone else writing an evaluator verdict;
  - the doer, and the reviewers it starts, reading how work is scored: the Stakes scripts, hooks,
    evaluator's instructions and per-run checks/calibration. Seeing the grader invites tuning to it;
  - the doer writing Stakes state outside its run's private folder, changing the plugin, running
    Stakes commands that approve, check or score, or starting agents other than Stakes reviewers
    and doers (a general agent would not be bound by these rules).

It also binds the calling session to a run whenever that session drives the run through the stakes
CLI, because the hook always sees the session id and the CLI may not.

A crashing pre-tool hook would deny every tool call, so this never raises. On an internal error it
denies only commands that look like publishing. This is a guardrail against mistakes, not a sandbox:
a determined shell command can still get around text matching.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "stakes" / "scripts"))

MIN_PYTHON = (3, 10)
PUBLISH = re.compile(
    r"\bgit\b(?:\s+(?:-C|-c|--git-dir|--work-tree)\s+(?:\"[^\"]*\"|'[^']*'|\S+)|\s+-{1,2}[\w-]+(?:=\S+)?)*\s+push\b"
    r"|\bgh\s+pr\s+(?:create|merge|ready|edit|comment|review|close|reopen)\b"
    r"|\bgh\s+(?:repo|release)\s+(?:create|edit|delete|upload|fork|sync|rename|archive)\b"
    r"|\bgh\s+issue\s+(?:create|comment|edit|close|reopen|delete)\b"
    r"|\bgh\s+api\b.*(?:-X\s*|--method[\s=]+)(?:POST|PUT|PATCH|DELETE)\b"
    r"|\bgh\s+api\b.*\s(?:-f|-F|--field|--raw-field|--input)\s"
    r"|\baz\s+repos\s+pr\s+(?:create|update)\b",
    re.I,
)
PUBLISH_TOOL = re.compile(
    r"(?:create|merge|update)_pull_request|push_files|create_or_update_file|delete_file|create_branch"
    r"|create_repository|fork_repository|create_release|add_(?:issue|pull_request)_comment|create_issue",
    re.I,
)
WRITE_TOOLS = {"edit", "create", "write", "multiedit", "notebookedit", "str_replace_editor", "apply_patch"}
# file tools whose path is optional; without one they act on the working directory
DEFAULT_ROOT_TOOLS = {"view", "read", "grep", "glob", "ls", "notebookread"}
PATH_KEYS = ("path", "file_path", "filePath", "notebook_path", "paths", "directory", "dir")
EVALUATOR = re.compile(r"^(?:stakes[:/])?evaluator$")
DOER = re.compile(r"^(?:stakes[:/])?doer$")
REVIEWER = re.compile(r"^(?:stakes[:/])?reviewer$")
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
# what the doer may not see: scoring code, checks and calibration, hooks, and evaluator instructions
HIDDEN_FROM_DOER = ("skills/stakes/scripts", "hooks", "agents/evaluator.agent.md")
# Stakes CLI subcommands that approve, change state, check or score: the router's alone
ROUTER_CLI = {"start", "resume", "restart", "pause", "delete", "present-rubric", "approve-rubric", "present-plan",
              "confirm-plan", "present-question", "resolve-question", "dismiss-pending", "preflight-checks",
              "lock-rubric", "save-rubric", "attempt-done", "run-checks", "attach-reviews", "score",
              "present-waiver", "waive-verification", "profile-save"}
ROUTER_CALL = re.compile(r"stakes_run(?:\.py)?[\"')\s]*\s(?:--session[\s=]+\S+\s+)?([a-z][a-z-]*)", re.I)
DOER_AGENTS = (DOER, REVIEWER)
LAUNCH_TOOLS = {"task", "agent"}
SEARCH_TOOLS = {"grep", "glob", "rg", "search"}
# running a bundled script (the Stakes CLI or a rubric's metric check) is fine; reading it is not
SCRIPT_CALL = re.compile(r"(?:&\s*)?[\"']?[^\s\"';|&]*python[\d.]*(?:\.exe)?[\"']?(?:\s+-[a-z]\S*)*\s+"
                         r"(?:\"[^\"]*/skills/stakes/scripts/[\w.-]+\.py\"|'[^']*/skills/stakes/scripts/[\w.-]+\.py'"
                         r"|[^\s\"';|&]*/skills/stakes/scripts/[\w.-]+\.py)[^;|&\n]*", re.I)
SEARCH_VERBS = re.compile(
    r"\b(?:grep|egrep|rg|ag|ack|findstr|select-string|sls|find|get-childitem|gci|dir|ls|tree|xargs)\b", re.I)
READ_VERBS = re.compile(
    r"\b(?:cat|type|more|less|head|tail|sed|awk|grep|egrep|rg|findstr|select-string|sls|get-content|gc|cp|copy"
    r"|copy-item|xcopy|robocopy|code|notepad|vim?|nano|base64|xxd|od|strings|tar|zip|7z|compress-archive"
    r"|import|inspect|getsource|read_text|open)\b", re.I)
VERDICT = "verdict.json"
VERDICT_PATH = re.compile(r"/packets/attempt-\d+/verdict\.json$")
STAKES_CLI = re.compile(r"stakes_run(?:\.py)?\b.*?--run[\s=]+[\"']?([0-9a-f]{6})\b", re.I)


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _slash(text: str) -> str:
    return text.replace("\\", "/").lower()


def parse(payload: dict) -> dict:
    """One shape for both the Copilot (camelCase) and Claude (snake_case) payloads."""
    tool = str(payload.get("toolName") or payload.get("tool_name") or "")
    args = payload.get("toolArgs", payload.get("tool_input")) or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            pass
    tool_name = tool.lower().rsplit("/", 1)[-1]
    if isinstance(args, dict):
        patch = next((args[key] for key in ("command", "patch", "input")
                      if isinstance(args.get(key), str)), "")
    else:
        patch = args if isinstance(args, str) else ""
    if tool_name == "apply_patch" or (tool_name == "edit" and patch.startswith("*** Begin Patch")):
        args = {"paths": re.findall(
            r"(?m)^\*\*\* (?:Add File|Update File|Delete File|Move to): ([^\r\n]+)\r?$", patch)}
    elif isinstance(args, str):
        args = {"command": args}
    agents = [str(payload.get(k) or "").strip().lower() for k in ("agentType", "agent_type", "agentName", "agent_name")]
    return {
        "session": payload.get("sessionId") or payload.get("session_id"),
        # a subagent has its own session id; its parent's binds it to the parent's run
        "parent": payload.get("parentAgentId") or payload.get("parent_agent_id"),
        "tool": tool,
        "args": args if isinstance(args, dict) else {"value": args},
        "cwd": str(payload.get("cwd") or ""),
        "evaluator": any(EVALUATOR.match(a) for a in agents),
        "role": next((name for name, pattern in (("evaluator", EVALUATOR), ("doer", DOER), ("reviewer", REVIEWER))
                      if any(pattern.match(a) for a in agents)), None),
    }


def _resolve(path: str, cwd: str) -> str:
    """Absolute, normalised, slash-separated and lowercased, so relative and `..` paths compare."""
    path = os.path.expanduser(path)
    if not os.path.isabs(path) and cwd:
        path = os.path.join(cwd, path)
    return _slash(os.path.normpath(path))


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _targets(call: dict, home: str) -> tuple[list[str], list[str]]:
    """Paths the call names: (structured path arguments, stakes-home paths mentioned in other text).

    Text mentions keep quoted paths whole, so a folder name with spaces is not cut short.
    """
    args, cwd = call["args"], call["cwd"]
    structured = [_resolve(v, cwd) for key in PATH_KEYS for v in _strings(args.get(key))]
    text = _slash(" ".join(s for k, v in args.items() if k not in PATH_KEYS for s in _strings(v)))
    start = rf"(?:{re.escape(home)}|~/\.stakes)"
    found = re.finditer(rf"\"({start}[^\"]*)\"|'({start}[^']*)'|({start}[^\s\"'`;|&)]*)", text)
    mentioned = [_resolve(next(g for g in m.groups() if g is not None), cwd) for m in found]
    return structured, mentioned


def _bound_runs(call: dict, runs: list[dict]) -> list[dict]:
    callers = {call["session"], call.get("parent")} - {None}
    return [r for r in runs if callers & set(r.get("sessions", []))]


def _evaluator_run(call: dict, active: list[dict]) -> tuple[dict | None, str | None]:
    """The one run whose pending attempt this evaluator is judging, or why there is not exactly one.

    The caller's (or its parent's) session names the run. Unbound, the only run waiting for a verdict
    is assumed. Zero or several candidates grant nothing, so an evaluator can never act on another run.
    A paused run is never evaluated; it must be resumed first.
    """
    waiting = [r for r in active if r.get("pending") and r["status"] == "in_progress"]
    candidates = _bound_runs(call, waiting) if _bound_runs(call, active) else waiting
    if len(candidates) == 1:
        return candidates[0], None
    if not candidates:
        return None, ("stakes: no in-progress stakes attempt is waiting for this evaluator; run attempt-done "
                      "first, or resume the paused run.")
    ids = ", ".join(sorted(r["id"] for r in candidates))
    return None, (f"stakes: runs {ids} are all waiting for a verdict, so this evaluator cannot be tied to one. "
                  "Score or pause the others, then evaluate one run at a time.")


def _evaluator_denial(call: dict, tool: str, structured: list[str], targets: list[str], active: list[dict],
                      runs_root: str) -> str | None:
    """The evaluator touches only its pending packet and its run's worktree, and writes only the verdict."""
    run, problem = _evaluator_run(call, active)
    if problem:
        return problem
    packet = f"{runs_root}{run['id']}/packets/attempt-{run['pending']}"
    allowed = (packet, _resolve(run["worktree"], ""))
    if not all(any(_inside(p, a) for a in allowed) for p in targets):
        return ("stakes: the evaluator may use only its packet and the run's worktree, with explicit paths; "
                "not private notes, the journal, memory, the registry, other runs or other folders.")
    if tool in WRITE_TOOLS and set(structured) != {f"{packet}/{VERDICT}"}:
        return f"stakes: the evaluator may only write {packet}/{VERDICT}."
    return None


def _writes_verdict(call: dict, tool: str, command: str | None, text: str, structured: list[str],
                    mentioned: list[str], runs_root: str) -> bool:
    """Someone other than the evaluator writing a verdict: a file tool by its path, or a shell command
    that names verdict.json together with a run location, or runs inside one (the command may change
    directory before writing, so its starting directory alone is not enough)."""
    if tool in WRITE_TOOLS:
        return any(_inside(p, runs_root) and VERDICT_PATH.search(p) for p in structured)
    if command is None or VERDICT not in text:
        return False
    cwd = _resolve(".", call["cwd"]) if call["cwd"] else ""
    return bool((cwd and _inside(cwd, runs_root)) or any(_inside(p, runs_root) for p in mentioned)
                or "/packets/attempt-" in text)


def _ancestors(path: str, root: str) -> list[str]:
    """`root` and every folder between it and `path`."""
    parts = path[len(root):].strip("/").split("/")[:-1]
    return [root] + [root + "/" + "/".join(parts[:i]) for i in range(1, len(parts) + 1)]


def _rubric_checks(active: list[dict]) -> list[str]:
    """Check commands in active runs' rubrics: the doer may always run these exactly as written."""
    import state
    checks = []
    for r in active:
        rubric = state.read_json(state.run_dir(r["id"]) / "rubric.json", {})
        criteria = rubric.get("criteria") if isinstance(rubric, dict) else None
        for c in criteria if isinstance(criteria, list) else []:
            if isinstance(c, dict) and isinstance(c.get("check"), str) and c["check"].strip():
                checks.append(c["check"].replace("\r\n", "\n").strip())
    return sorted(checks, key=len, reverse=True)


def _launched_agent(args: dict) -> str:
    return str(args.get("agent_type") or args.get("subagent_type") or args.get("agentType") or "").strip().lower()


def _doer_denial(call: dict, tool: str, command: str | None, text: str, structured: list[str],
                 mentioned: list[str], home: str, active: list[dict]) -> str | None:
    """Keep the doer (and the reviewers it starts) away from the grader and out of Stakes state."""
    plugin = _slash(str(PLUGIN_ROOT))
    import state
    checks = [_slash(str(state.run_dir(r["id"]) / "checks")) for r in active]
    hidden = [f"{plugin}/{part}" for part in HIDDEN_FROM_DOER] + checks
    worktrees = [_resolve(r["worktree"], "") for r in active]
    private = [f"{home}/runs/{r['id']}/private" for r in active]

    def hidden_path(path: str) -> bool:
        return any(_inside(path, h) for h in hidden) and not any(_inside(path, w) for w in worktrees)

    def covers_hidden(path: str) -> bool:
        """A search rooted at or above a hidden path reaches it."""
        return any(_inside(h, path) for h in hidden) and not any(_inside(path, w) for w in worktrees)

    grader = ("stakes: the doer and reviewers work to the rubric, not to how it is computed. Scoring code, "
              "checks, calibration and the evaluator's instructions are off limits; run the rubric's checks "
              "to see results.")
    if any(hidden_path(p) for p in structured):
        return grader
    if tool in SEARCH_TOOLS:
        roots = structured or ([_resolve(".", call["cwd"])] if call["cwd"] else [])
        if any(covers_hidden(p) for p in roots):
            return grader
    if command is not None:
        rest = command.replace("\r\n", "\n")
        for check in _rubric_checks(active):
            rest = rest.replace(check, " ")
        rest = _slash(SCRIPT_CALL.sub(" ", _slash(rest)))
        if call["role"] in ("doer", "reviewer") and (
                "stakes_checks" in rest.lower() or any(path in rest for path in checks)):
            return grader
        if any(h in rest for h in hidden) and READ_VERBS.search(rest):
            return grader
        roots = set(hidden)
        for path in hidden:
            root = plugin if _inside(path, plugin) else home
            roots.update(_ancestors(path, root))
        if SEARCH_VERBS.search(rest) and any(
                re.search(re.escape(a) + r"/?(?=[\s\"'`;|&)*]|$)", rest) for a in roots):
            return grader
    if call["role"] != "doer":
        return None

    if tool in LAUNCH_TOOLS:
        agent = _launched_agent(call["args"])
        if not any(pattern.match(agent) for pattern in DOER_AGENTS):
            return ("stakes: the doer starts only Stakes reviewers (stakes:reviewer) and helper doers "
                    "(stakes:doer), so every agent in its team follows the same rules.")
    if tool in WRITE_TOOLS:
        for path in structured:
            if _inside(path, plugin) and not any(_inside(path, w) for w in worktrees):
                return "stakes: the doer may not change the Stakes plugin."
            if _inside(path, home) and not any(_inside(path, a) for a in worktrees + private):
                return ("stakes: the doer writes only its worktree and its run's private folder (plan, journal, "
                        "verification record). The rubric, brief, packets and verdicts belong to Stakes.")
    if command is not None:
        router = [m.group(1).lower() for m in ROUTER_CALL.finditer(command) if m.group(1).lower() in ROUTER_CLI]
        if router:
            return (f"stakes: `{router[0]}` belongs to the Stakes router. Finish your step and return to it; "
                    "approvals, checks and scoring happen there.")
        outside = [p for p in mentioned if not any(_inside(p, a) for a in worktrees + private)]
        if outside and "stakes_run" not in command.lower():
            return ("stakes: from the shell the doer may touch only its worktree and its run's private folder. "
                    "Read other run files with the file tools.")
    return None


def decide(call: dict) -> str | None:
    """The reason to deny the call, or None to allow it."""
    import state  # local import: a missing or broken skill folder must not break every tool call

    tool = call["tool"].lower().rsplit("/", 1)[-1]
    command = call["args"].get("command") if isinstance(call["args"].get("command"), str) else None
    text = _slash(" ".join(_strings(call["args"])))
    home = _slash(str(state.home()))
    runs_root = f"{home}/runs/"
    active = [r for r in state.load_registry().values() if r["status"] in state.ACTIVE]
    structured, mentioned = _targets(call, home)
    targets = structured + mentioned

    if call["evaluator"]:
        if command is not None:
            return "stakes: the evaluator has no shell access; it reads the packet and the worktree."
        if not structured and tool in DEFAULT_ROOT_TOOLS and call["cwd"]:
            targets.append(_resolve(".", call["cwd"]))
        reason = _evaluator_denial(call, tool, structured, targets, active, runs_root) \
            if targets or tool in WRITE_TOOLS else None
        if reason:
            return reason
    elif _writes_verdict(call, tool, command, text, structured, mentioned, runs_root):
        return f"stakes: only the evaluator writes {VERDICT}, and the shell may not touch it."
    if call.get("role") in ("doer", "reviewer"):
        reason = _doer_denial(call, tool, command, text, structured, mentioned, home, active)
        if reason:
            return reason

    publishing = (command is not None and PUBLISH.search(command)) or PUBLISH_TOOL.search(call["tool"])
    if not publishing:
        return None
    cwd = _resolve(".", call["cwd"]) if call["cwd"] else ""
    # the evaluator only exists to judge a run, so it never publishes while any run is active
    bound = {r["id"] for r in (active if call["evaluator"] else _bound_runs(call, active))}
    for r in active:
        worktree = _slash(r["worktree"])
        # an in-progress run also guards its original checkout, in case no session was bound to it
        origin = _slash(r.get("repo_path", "")) if r["status"] == "in_progress" else ""
        if (r["id"] in bound or worktree in text or f"stakes/{r['id']}" in text
                or (cwd and _inside(cwd, worktree)) or (origin and (origin in text or (cwd and _inside(cwd, origin))))):
            return (f"stakes: run {r['id']} is active and stakes never publishes on your behalf. "
                    "Review the local branch and push it yourself when the run is finished.")
    return None


def bind_session(call: dict) -> None:
    """Record the caller's session on a run when it drives that run through the stakes CLI.

    The hook always sees the session id; the CLI may not, so this is what reliably ties a session
    (and its subagents) to its run for the publishing and evaluator rules.
    """
    import state

    command = call["args"].get("command")
    if not isinstance(command, str) or not call["session"] or call["evaluator"]:
        return
    m = STAKES_CLI.search(command)
    if not m:
        return
    run = state.load_registry().get(m.group(1).lower())
    if run and call["session"] not in run.get("sessions", []):
        state.update_run(run["id"], lambda r: state.remember_session(r, call["session"]))


def deny(reason: str) -> None:
    print(json.dumps({
        "permissionDecision": "deny", "permissionDecisionReason": reason,
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                               "permissionDecisionReason": reason},
    }))


def main() -> int:
    if sys.version_info < MIN_PYTHON:
        return 0  # stakes needs 3.10+; never block tool calls because of an old interpreter
    raw, call = "", None
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
        call = parse(json.loads(raw or "{}"))
        reason = decide(call)
    except Exception as exc:  # noqa: BLE001 - a hook must never crash
        reason = f"stakes guard error ({exc}); blocked because this looks like publishing." \
            if PUBLISH.search(raw) or PUBLISH_TOOL.search(raw) else None
    if reason:
        deny(reason)
    elif call:
        try:
            bind_session(call)
        except Exception:  # noqa: BLE001 - binding is best effort and must never block a call
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
