# stakes

**An AI agent that works as if its job depends on it, because it does.**

You give stakes a task, even a rough stream of thought. One accountable professional prepares an
independently reviewed plan for your approval, then has at most **two attempts** to meet a
standards-based rubric. Automated checks decide measurable criteria; an independent reviewer can
block retention on material, evidence-backed conflicts with the agreed goals. Speed earns nothing;
quality does.

Works for coding tasks and for non-code work such as feature proposals.

![How stakes works](docs/architecture.svg)

## Install

Needs Python 3.10+, Git and Copilot CLI on your PATH. The project must be a Git repository with
at least one commit. No clone of this repository is needed. Install once:

```
# Copilot CLI (in your terminal)
copilot plugin marketplace add nmallick1/stakes
copilot plugin install stakes@stakes

# Claude Code (inside a session)
/plugin marketplace add nmallick1/stakes
/plugin install stakes@stakes
```

## Use

Start Copilot CLI in the project you want to work on:

```powershell
Set-Location C:\Projects\P1
copilot
```

Trust the project folder when prompted, then inside Copilot:

Inside your AI tool, in any Git repository, type `/stakes` followed by the work:

```
/stakes add retry with backoff to the upload client, it keeps failing on flaky wifi, also log it
/stakes propose an offline mode for the mobile app
/stakes list                     # runs in this repo
/stakes list all                 # runs in every repo, with their session ids
/stakes resume <id>              # continue a paused run, even from a new session
/stakes restart <id>             # new run at the original base, with prior feedback
/stakes delete <id>              # remove run records and a clean worktree; preserve branch and memory
/stakes feedback <id> <lesson>   # your review, remembered above the evaluator's
/stakes memory                   # what stakes has learned
```

You never run Python yourself. The skill calls its own scripts for everything that must be decided
by code (brief checks, rubric locking, scoring, the keep/retry decision). The `stakes/` Python
package in this repo is the old prototype, not the way to use stakes.

## How a run works

1. **Restate the requirement.** Your notes become a clear brief: everything you asked for as numbered,
   testable acceptance criteria, plus what a senior practitioner would add (marked "added") and the
   quality bar. Nothing you asked for is dropped. Stakes shows the brief and pauses for your reply
   before selecting a role. Reply normally in the same conversation; no new `/stakes` command is needed.
   The same applies to rubric and plan approvals and other questions. Stakes shows their contents
   and path before waiting. Where prompt hooks are supported, a session-scoped reminder restores
   pending context. Stakes does not use a structured question tool; questions and replies are
   conversational. It does not change host settings; a host that mandates such a tool may prevent
   Stakes from continuing.
2. **Choose one accountable professional** for the main responsibilities, including a specialty or
   jurisdiction when relevant. Profiles are reusable; other specialists may review, and you can
   override the choice.
3. **Approve a rubric.** Reuse or draft criteria for this professional and deliverable, grounded
   in relevant, cited standards. A new rubric is independently reviewed and presented for approval.
   Stakes ships source-cited general rubrics for code work by a **Principal software engineer** or
   **Security engineer** (`plugin/skills/stakes/rubrics/`); you approve a shipped rubric once, like
   any new rubric, and later runs reuse it.
4. **Plan and review.** A reviewer independently examines the complete plan. You see the summary
   first, then the details and unresolved matters, and approve them before implementation. The plan
   includes an independent system-design assessment when warranted, adapted to the profession for
   non-coding work. The plan considers manageable work units appropriate to the task, such as PRs
   for development, a research plan and findings report for UX, or itinerary and reservation details
   for travel.
   Checks are approved and rehearsed before the rubric locks and the delivery worktree is created.
5. **Work and evaluate.** A new task starts from the project's committed `HEAD` in a separate local
   Git worktree. Automated checks run against the submitted snapshot, and an independent reviewer
   examines it for concrete blind spots. For coding work, independent specialists also review
   quality, simplicity, robustness, scalability and maintainability. The scorer allows one
   correction attempt, then retains or fires.
6. **Hand off to you.** Local commits and review notes show the verdict, check results, independent
   reviewer findings and advisory 0–7 ratings, including disputed or subjective matters, and remaining
   limitations. For multiple work units, they include the units and their
   order and dependencies. **stakes never pushes, opens PRs or merges; you publish.**
7. **Learn.** `/stakes feedback <id> <lesson>` saves your guidance for the repository in private
   Markdown memory. It applies only to that repository unless you say it applies everywhere, and it
   takes precedence over evaluator lessons. Role- and task-specific lessons are kept separately.
   Restarting creates a new run at the original base; prior work is not copied, and the old run
   remains available.

You decide the requirements and trade-offs; reviewers advise. Your feedback
guides future work, but it doesn't replace check results or change a recorded verdict.

Runs can be listed, resumed and deleted (`/stakes list`, `/stakes list all`, `/stakes resume <id>`,
`/stakes delete <id>`), and tool or network failures pause a run instead of costing an attempt.
Host limitations are disclosed without asking you to accept gaps; a run still pauses if a required
step cannot be performed.

## Supported tools

One shared core (a skill, three agents, stdlib Python scripts and a guard hook) installed through the
Claude Code plugin format, which Copilot CLI also reads. A tool is listed as verified only after it
has been tested.

| Tool | v0.1 state |
|---|---|
| Copilot CLI (1.0.121+) | Plugin installation and guard verified; the revised workflow has not yet been verified end to end |
| Claude Code | Same plugin and hook format; not yet tested |
| VS Code, Codex CLI, Cursor, Gemini CLI, OpenCode | Not yet: generated adapters come later, one tool at a time |

## Status

| Part | State |
|---|---|
| Plugin | v0.1 built: `plugin/` (design: [docs/design.md](docs/design.md)) |
| Tests | `python -m unittest discover -s tests` (plugin scripts, guard hook, prototype) |
| Python prototype | Reference only, benchmarked on SWE-bench: [docs/prototype.md](docs/prototype.md) |
### The prototype (reference only)

The `stakes/` Python package is the original prototype the plugin is built from. It is kept for
benchmarking and will be retired once the plugin replaces it; it is **not** how you use stakes.
Python 3.10+, no dependencies for the demo and tests:

```
python -m stakes                        # demo: simulated challenges with memory, then real code checks
python -m unittest discover -s tests    # tests
```

Its command-line runner and the SWE-bench harness are described in [docs/prototype.md](docs/prototype.md).

## Safety and limits

- **No auto-publishing.** While a run is active, a guard hook denies `git push`, PR creation and
  merges from that session, its subagents, or anything touching the run's worktree or branch. While
  a run is in progress it also denies them from your original checkout of that repository.
- **The guard is a guardrail, not a sandbox.** It matches commands and paths as text; a determined
  workaround (for example a script that pushes) is not caught. A Git worktree separates files, not
  processes.
- **Checks run on your machine.** With your approval, checks first run against a temporary base
  worktree before the rubric locks, then against each attempt. They use Windows PowerShell on Windows
  and `sh` on POSIX. The worktree is reset after each check, a check that changes tracked files
  fails, and a check that times out is killed with everything it started.
- Automated checks only establish what they actually test. The scorer checks the structure and
  goal linkage of reviewer findings, but cannot independently establish whether their evidence or
  judgment is correct. Subjective ratings are advisory and do not decide retention. Approval and
  reviewer independence and revision limits rely on the host's interaction and permissions.
- Memory and run state are local under `~/.stakes` and do not automatically transfer to another
  machine. Uncommitted changes in the original checkout are not part of a new run's starting point.
- Rubrics that can't cite current standards stop the run rather than invent authority.

## License

[MIT](LICENSE)
