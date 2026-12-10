# stakes

**An AI agent that works as if its job depends on it, because it does.**

You give stakes a task, even a rough stream of thought. It has at most **3 attempts** to convince an
**independent evaluator** that the result is good enough to keep. Speed earns nothing; only quality
does: completeness, no regressions or security holes, reuse, simplicity, robustness, scalability and
long-term maintainability. Wherever possible the score is computed by code, not by an LLM's opinion.

Works for coding tasks and for non-code work such as feature proposals.

![How stakes works](docs/architecture.svg)

## Install

Needs Python 3.10+ and Git on your PATH. Install once:

```
# Copilot CLI (in your terminal)
copilot plugin marketplace add nmallick1/stakes
copilot plugin install stakes@stakes

# Claude Code (inside a session)
/plugin marketplace add nmallick1/stakes
/plugin install stakes@stakes
```

## Use

Inside your AI tool, in any Git repository, type `/stakes` followed by the work:

```
/stakes add retry with backoff to the upload client, it keeps failing on flaky wifi, also log it
/stakes propose an offline mode for the mobile app
/stakes list                     # runs in this repo
/stakes list all                 # runs in every repo, with their session ids
/stakes resume <id>              # continue a paused run, even from a new session
/stakes feedback <id> <lesson>   # your review, remembered above the evaluator's
/stakes memory                   # what stakes has learned
```

You never run Python yourself. The skill calls its own scripts for everything that must be decided
by code (brief checks, rubric locking, scoring, the keep/retry decision). The `stakes/` Python
package in this repo is the old prototype, not the way to use stakes.
## How a run works

1. **Restate the requirement.** Your notes become a clear brief: everything you asked for as numbered,
   testable acceptance criteria, plus what a senior engineer would add (marked "added") and the
   quality bar. Nothing you asked for is dropped. You confirm the brief.
2. **Plan, then review the whole plan** with specialist reviewers (security, SRE, blind spots,
   regression, QA, …), staffed to the work.
3. **Lock a rubric.** If none exists for this kind of work, one is drafted from cited, current industry
   standards (you approve it the first time). Most of its weight must be measurable by code.
4. **Work in attempts** (max 3) in a separate local Git worktree. Each attempt builds on the last plus
   the evaluator's feedback; a worse attempt is rolled back to the best one.
5. **Evaluate.** Code checks first, then an independent evaluator (a different vendor's model where
   possible) for what code can't measure. A script, not the agent, decides: retained → stop early;
   otherwise try again.
6. **Hand off to you.** Local branches and PR description files, with a verdict showing code-scored and
   judged parts separately. **stakes never pushes, opens PRs or merges; you publish.**
7. **Learn.** Lessons, with your feedback ranked highest, go into private Markdown memory for next time.

Runs can be listed and resumed (`/stakes list`, `/stakes list all`, `/stakes resume <id>`), and
tool or network failures pause a run instead of costing an attempt.

## Supported tools

One shared core (a skill, three agents, stdlib Python scripts and a guard hook) installed through the
Claude Code plugin format, which Copilot CLI also reads. A tool is listed as verified only after it
has been tested.

| Tool | v0.1 state |
|---|---|
| Copilot CLI (1.0.121+) | Verified: installs from this repo's marketplace, `/stakes` runs the skill, the guard blocks `git push` during a run and confines the evaluator to its packet |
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
- **Evaluator boundary.** The evaluator may read only its attempt's packet and the worktree, and may
  write only its verdict; other agents cannot write the verdict. It is tied to one run; evaluate one
  run at a time per session. In Claude Code the evaluator is the same vendor's model, so the verdict
  says so.
- Rubrics that can't cite current standards stop the run rather than invent authority.

## License

[MIT](LICENSE)
