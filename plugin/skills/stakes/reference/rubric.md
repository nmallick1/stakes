# Step: lock the rubric

The rubric decides the verdict. It has **general criteria** for the work type (cited industry
standards, reused across runs) and **task criteria** (one or more per acceptance criterion).
Every criterion is scored 0-7. `STAKES lock-rubric` validates it and locks its fingerprint with the
brief; any later change to either makes scoring fail.

## 1. General criteria

`STAKES saved-rubric --work-type <type>` tells you whether the user has approved general criteria
for this work type before.

- **Saved:** copy its criteria into this run's rubric with titles, levels, weights, anchors and
  sources unchanged. Saved criteria carry no `check` command, because commands belong to one
  repository: write a `check` for this repository's toolchain for every A/B criterion.
- **Not saved:** ask the `standards-author` agent to draft them, then a `reviewer` to check source
  validity, coverage and the measurement levels. Show the user the criteria with their sources and
  ask for approval (first time only). After the rubric locks, run `STAKES save-rubric --run <id>`
  so later runs reuse them.

If current sources cannot be fetched and cited, stop and ask the user for an explicit fallback.
Never invent authority.

## 2. Task criteria

Add criteria that score the brief's acceptance criteria. Each lists the ACs it covers in `ac`
(instead of `sources`). Every AC must be covered by at least one criterion. Turn each `Verify:` line
into a check command wherever possible.

## 3. Measurement levels: code first

| Level | Decided by | Needs |
| --- | --- | --- |
| A | a command's exit code (0 = pass, scored 7; otherwise 0) | `check` |
| B | a command that verifies structured facts the deliverable carries (a risk table where each risk has a mitigation, metrics with numbers, links that resolve) | `check` |
| C | the evaluator, but a score below 6 needs verifiable proof | `reason` |
| D | the evaluator's judgment | `reason` |

- At least 60% of the weight must be A/B for `code`, 40% for `document`.
- C and D need a `reason` (20+ characters) saying why code cannot measure it. Weak reasons get the
  criterion redesigned.
- `gate` (`hard` or `instant`) only on A/B. A failed hard gate blocks retention; a failed instant gate
  fires the run at once. Use instant only for unacceptable outcomes (for example a security scan
  failing).
- Checks run in the worktree with the user's approval, on the host, not in a sandbox. They must not
  change tracked files or publish: a check that changes tracked files (for example a formatter not in
  its check-only mode) fails, because it did not check the attempt as committed. The worktree is
  reset after every check. They receive `STAKES_PACKET` (the attempt's packet folder) and
  `STAKES_RUN`. Use Windows PowerShell on Windows and `sh` on
  POSIX. Write every check for that shell; Stakes parses each command with the selected shell before
  locking the rubric, without executing it. Prefer the project's own test and lint commands. A check
  may run for up to 900 seconds unless the criterion sets `timeout`.
- You may not weaken a check after locking. The evaluator also looks for tests that were weakened
  to pass.

## 4. File: `rubric.json`

```json
{
  "work_type": "code",
  "criteria": [
    {
      "id": "tests-pass", "title": "Project tests pass", "level": "A", "weight": 3, "gate": "hard",
      "anchors": {"0": "any test fails", "7": "all tests pass"},
      "check": "python -m pytest -q",
      "sources": [{"title": "...", "url": "https://...", "accessed": "2025-01-31"}]
    },
    {
      "id": "ac-1-export", "title": "Export writes valid CSV", "level": "A", "weight": 2,
      "anchors": {"0": "missing or invalid", "7": "valid for all fixture inputs"},
      "check": "python -m pytest -q tests/test_export.py", "ac": ["AC-1"]
    },
    {
      "id": "design-tradeoffs", "title": "Design fits the codebase", "level": "D", "weight": 1,
      "anchors": {"0": "bolted on, duplicates existing code", "4": "works, some missed reuse",
                  "7": "extends existing abstractions; simplest design that meets the brief"},
      "reason": "Whether a design fits the surrounding architecture needs reading code in context.",
      "sources": [{"title": "...", "url": "https://...", "accessed": "2025-01-31"}]
    }
  ]
}
```

Before locking, show the user the commands and obtain approval to execute project code on the host.
Run `STAKES preflight-checks --run <id>`; it runs the checks on a disposable worktree at the original
base and reports output without scoring. An expected failing test is not a broken check; inspect
failures for missing commands, dependencies, invalid arguments, timeouts, or other infrastructure
errors. Correct those and repeat preflight as needed. A check for a new file or behavior may only
become meaningful after implementation; do not weaken the acceptance bar to make the baseline pass.

Then `STAKES lock-rubric --run <id>` and fix every error it reports.
