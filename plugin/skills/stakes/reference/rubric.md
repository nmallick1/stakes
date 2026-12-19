# Step: lock the rubric

The rubric decides the verdict. It has **general criteria** for the work type (cited industry
standards, reused across runs) and **task criteria** (one or more per acceptance criterion).
Automated criteria score 0 or 7; H criteria receive advisory reviewer ratings in workflow version 3.
`STAKES lock-rubric` validates it and locks its fingerprint with the
brief; any later change to either makes scoring fail.

## 1. General criteria

`STAKES saved-rubric --work-type <type> --profile "<professional and specialty>"` tells you
whether the user has approved general criteria for this profile and deliverable type before.
Use a sufficiently specific profile for the specialty and jurisdiction; do not reuse, for example,
a UX research rubric for an attorney merely because both deliver documents.

- **Saved:** copy its criteria into this run's rubric with titles, levels, weights, anchors and
  sources unchanged. Saved criteria carry no `check` command, because commands belong to one
  repository: write a `check` for this repository's toolchain for every A/B criterion.
- **Not saved, but `builtin` is present:** Stakes ships general criteria for this profile. Copy
  them unchanged as for a saved rubric, writing a `check` for every A/B criterion. Have a
  `reviewer` confirm they fit this task, then show them to the user with their sources and ask for
  approval before planning (first time only). After the rubric locks, run
  `STAKES save-rubric --run <id>` so later runs reuse them.
- **Neither:** ask the `standards-author` agent to draft them for the selected profile, then a `reviewer` to check source
  validity, coverage and the measurement levels. Show the user the criteria with their sources and
  ask for approval before planning (first time only). After the rubric locks, run `STAKES save-rubric --run <id>`
  so later runs reuse them.

If current sources cannot be fetched and cited, stop and request an explicit fallback using
the skill's **Pending user responses** instructions.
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
| H | independent review: advisory 0-7 rating and concrete evidence-backed findings | `reason` |

- Prefer meaningful A/B checks, but never misrepresent a subjective proxy as proof of quality.
  Use H when a criterion cannot be objectively automated and explain why in `reason` (20+
  characters). H ratings do not determine retention; the evaluator may identify a material,
  evidence-backed conflict.
- `gate` may be `hard` on A/B. Every failed automated check blocks retention; all failures have
  one correction attempt. Do not use instant gates in new runs.
- Checks run in the worktree with the user's approval, on the host, not in a sandbox. They must not
  change tracked files or publish: a check that changes tracked files (for example a formatter not in
  its check-only mode) fails, because it did not check the attempt as committed. The worktree is
  reset after every check. They receive `STAKES_PACKET` (the attempt's packet folder) and
  `STAKES_RUN`. Use Windows PowerShell on Windows and `sh` on
  POSIX. Write every check for that shell; Stakes parses each command with the selected shell before
  locking the rubric, without executing it. Prefer the project's own test and lint commands. A check
  may run for up to 900 seconds unless the criterion sets `timeout`.
- You may not weaken a check after locking. The independent plan reviewer examines the checks,
  including whether the doer can weaken them or whether they actually measure the criterion.
- Where meaningful checks do not exist, design and implement the required check scripts with the
  work. Specify them in the rubric and plan, get independent review, and test them against known-good
  and known-bad examples. If a check depends on a script not yet present at the original base,
  disclose the expected preflight failure and verify the script after it is created; do not treat
  a missing script as a passing check.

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
      "id": "design-tradeoffs", "title": "Design fits the codebase", "level": "H", "weight": 1,
      "anchors": {"0": "bolted on or duplicates code without an architectural need",
                  "4": "works, some missed reuse",
                  "7": "reuses code where it fits; simplest design for the product that meets the brief"},
      "reason": "Whether a design fits the surrounding architecture needs reading code in context.",
      "sources": [{"title": "...", "url": "https://...", "accessed": "2025-01-31"}]
    }
  ]
}
```

Before planning, obtain approval for new or materially changed general criteria; unchanged saved
general criteria retain their prior approval. For approval, run `STAKES present-rubric --run <id>`
and follow the skill's **Pending user responses** instructions, including showing the full rubric and its
absolute path. Run `STAKES approve-rubric --run <id>` after approval to record this run's fingerprint.
Before locking, show the user the commands and obtain approval to execute project code on the host.
Run `STAKES preflight-checks --run <id>`; it runs the checks on a disposable worktree at the original
base and reports output without scoring. An expected failing test is not a broken check; inspect
failures for missing commands, dependencies, invalid arguments, timeouts, or other infrastructure
errors. Correct those and repeat preflight as needed. A check for a new file or behavior may only
become meaningful after implementation; do not weaken the acceptance bar to make the baseline pass.

Then `STAKES lock-rubric --run <id>` and fix every error it reports.

## Legacy runs

Workflow version 2 requires user assessment for H. Runs before version 2 retain their existing rubric rules: C and D are evaluated by
the independent evaluator, A/B require at least 60% of code-rubric weight or 40% for documents,
and instant gates are permitted. For these runs, omit `--profile` when looking up an old saved
rubric. Do not mix new H criteria into a legacy run.
