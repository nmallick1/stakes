# stakes

**An AI agent that works as if its job depends on it, because it does.**

You give stakes a task, even a rough stream of thought. It has at most **3 attempts** to convince an
**independent evaluator** that the result is good enough to keep. Speed earns nothing; only quality
does: completeness, no regressions or security holes, reuse, simplicity, robustness, scalability and
long-term maintainability. Wherever possible the score is computed by code, not by an LLM's opinion.

Works for coding tasks and for non-code work such as feature proposals.

![How stakes works](docs/architecture.svg)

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

## Supported tools (planned)

One shared core (skills, agent definitions, rubrics, scripts) with small generated adapters for Copilot
CLI, Claude Code, VS Code (Copilot), Codex CLI, Cursor, Gemini CLI and OpenCode. Not every tool can
enforce every guarantee; at the start of a run stakes lists what's missing and only continues with
your OK.

## Status

| Part | State |
|---|---|
| Plugin design | Agreed: [docs/design.md](docs/design.md) |
| Plugin implementation | Not started |
| Python prototype | Working, 84 tests, benchmarked on SWE-bench: [docs/prototype.md](docs/prototype.md) |

### Try the prototype

Requires Python 3.10+; no dependencies for the demo and tests.

```
python -m stakes                        # demo: simulated challenges with memory, then real code checks
python -m unittest discover -s tests    # tests
```

Running it on a real project (`python -m stakes.solve`) and the SWE-bench harness are described in
[docs/prototype.md](docs/prototype.md).

## Safety

- No auto-publishing: pushes, PR creation and merges are blocked by a guard hook where the tool
  supports hooks.
- A Git worktree separates files; it is **not** a security sandbox. Running project code or tests on
  your machine needs your approval.
- Rubrics that can't cite current standards stop the run rather than invent authority.

## License

[MIT](LICENSE)
