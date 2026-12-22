# Step: lock the rubric

The rubric decides the verdict. It has **general criteria** for the work type (cited industry
standards, reused across runs) and **task criteria** (one or more per acceptance criterion).
Pass/fail checks (A/B) score 0 or 7, metric checks (M) score 0-7 from a measured number, and H
criteria receive advisory reviewer ratings in workflow version 3.
`STAKES lock-rubric` validates it and locks its fingerprint with the
brief; any later change to either makes scoring fail.

## 1. General criteria

`STAKES saved-rubric --work-type <type> --profile "<professional and specialty>"` tells you
whether the user has approved general criteria for this profile and deliverable type before.
Use a sufficiently specific profile for the specialty and jurisdiction; do not reuse, for example,
a UX research rubric for an attorney merely because both deliver documents.

- **Saved:** copy its criteria into this run's rubric with titles, levels, weights, anchors, points and
  sources unchanged. Saved criteria carry no `check` command, because commands belong to one
  repository: write a `check` for this repository's toolchain for every A/B/M criterion.
- **Not saved, but `builtin` is present:** Stakes ships general criteria for this profile. Copy
  them unchanged as for a saved rubric, writing a `check` for every A/B/M criterion. Have a
  `reviewer` confirm they fit this task, then show them to the user with their sources and ask for
  approval before planning (first time only). After the rubric locks, run
  `STAKES save-rubric --run <id>` so later runs reuse them. For the shipped Blog writer rubric,
  write each check as `python "<skill folder>/scripts/blog_check.py" <post> --check <criterion id>`
  (A) or `--metric <criterion id>` (M). Shipped code metrics name their `code_metrics.py` command in
  the title; see section 4.
- **Neither:** ask the `standards-author` agent to draft them for the selected profile, then a `reviewer` to check source
  validity, coverage and the measurement levels. Show the user the criteria with their sources and
  ask for approval before planning (first time only). After the rubric locks, run `STAKES save-rubric --run <id>`
  so later runs reuse them.

For coding work, add any dimensions from [coding-profile.md](coding-profile.md) that the saved or
shipped criteria miss, and obtain approval rather than silently weakening an existing rubric.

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
| M | a command that measures quality and prints a number; `points` turn it into 0-7 | `check`, `points` |
| H | independent review: advisory 0-7 rating and concrete evidence-backed findings | `reason` |

A and B are gates: they show the deliverable is complete and meets the brief. They do not show
how good it is. M criteria do, with math, so the quality promise rests on numbers anyone can
rerun rather than on a model's opinion.

- **Aim for at least 70% of the quality weight (M plus H) at level M.** Look for the domain's
  measurable signals of quality before settling for H: for code, how much of the change the tests
  run, the complexity and duplication it adds, new warnings on changed lines, benchmark results on
  a hot path the plan names; for writing, readability and the share of human-typical style; for
  documents, links that resolve, required sections present, claims with
  citations. Stakes shows the share when you present the rubric and warns below 70%; tell the user
  why the rest needs judgment rather than inventing a metric that does not measure the criterion.
- **The quality score** is the weighted mean of the M scores. An attempt is retained only with a
  quality score of at least 5 and no single M score below 2, on top of every A/B check passing.
  A metric whose check fails or prints no number scores 0 and blocks retention.
- **H weights** only express each criterion's share of the quality bar. H ratings never enter the
  score, and a material, evidence-backed finding against any H criterion blocks regardless of its
  weight.
- Prefer meaningful A/B/M checks, but never misrepresent a proxy as proof of quality.
  Use H when a criterion cannot be objectively measured and explain why in `reason` (20+
  characters). H ratings do not determine retention; the evaluator may identify a material,
  evidence-backed conflict.
- Omit `gate` in new runs: every failed check already blocks retention and gets one correction
  attempt. `gate` only affects legacy runs.
- Checks run in the worktree with the user's separate permission, on the host, not in a sandbox. They must not
  change tracked files or publish: a check that changes tracked files (for example a formatter not in
  its check-only mode) fails, because it did not check the attempt as committed. The worktree is
  reset after every check. They receive `STAKES_PACKET` (the attempt's packet folder),
  `STAKES_RUN` and `STAKES_BASE` (the commit the run started from). Use Windows PowerShell on Windows and `sh` on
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

## 4. Writing metric (M) checks

An M check prints whatever details help, then the measured number alone on its last output line,
and exits 0; exit non-zero only when it could not measure. `points` map scores `"0"` and `"7"` (and
optionally others) to values, rising or falling in one direction; Stakes interpolates between them
and clamps beyond the ends. Take the values from the criterion's sources, not from what this
attempt happens to reach.

Measure the change, not the whole codebase, so a messy repository does not sink a clean change
and a clean one does not hide a messy change. The bundled `scripts/code_metrics.py` compares the
worktree with `STAKES_BASE`:

- `python "<skill folder>/scripts/code_metrics.py" diff-coverage --report <file>`: % of changed
  executable lines the tests run. Produce the Cobertura XML or LCOV report earlier in the same
  check, for example `pytest --cov --cov-report=xml -q; python ... diff-coverage --report coverage.xml`.
- `... complexity`: highest cyclomatic complexity among functions the change added or made more
  complex. Needs `pip install lizard`; if the user does not want it installed, ask before
  replacing it.
- `... duplication`: % of added code lines in a block of 10+ lines repeated elsewhere.
- `... warnings -- <linter command>`: diagnostics on added lines only, for linters, type checkers
  and SAST tools that print `path:line` or `path(line,col)`.
- `... todo`: TODO, FIXME, HACK or XXX markers added.

Use the project's own tools for anything else measurable: benchmark latency against a baseline
recorded in preflight, bundle size, query counts. A number is only worth scoring if improving it
improves the deliverable. Doing so by gaming it (deleting tests to raise coverage, splitting a
function only to lower its complexity, suppressing a warning instead of fixing it) is a defect: the
evaluator reports it as a concrete finding, which blocks retention.

## 5. File: `rubric.json`

```json
{
  "work_type": "code",
  "criteria": [
    {
      "id": "tests-pass", "title": "Project tests pass", "level": "A", "weight": 3,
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
      "id": "changed-line-coverage", "title": "Tests run the changed code", "level": "M", "weight": 9,
      "points": {"0": 50, "4": 80, "7": 90},
      "anchors": {"0": "half or less of the changed lines run", "7": "90% or more of the changed lines run"},
      "check": "python -m pytest -q --cov --cov-report=xml; python \"<skill folder>/scripts/code_metrics.py\" diff-coverage --report coverage.xml",
      "sources": [{"title": "...", "url": "https://...", "accessed": "2025-01-31"}]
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

## 6. Approve, then preflight and lock

Before planning, obtain approval for new or materially changed general criteria. An unchanged,
previously approved general rubric keeps its approval and needs none again; task criteria follow
the confirmed brief. Run `STAKES present-rubric --run <id>` and follow the skill's **Pending user
responses**. Incorporate at most three rounds of feedback; if still unresolved, pause with the
approval-limit reason rather than guessing. Then run `STAKES approve-rubric --run <id>` to record
this run's fingerprint, after the user's approval or directly when none is needed.

After the plan is approved and the user has separately permitted running the checks, run
`STAKES preflight-checks --run <id>`; it runs the checks on a disposable worktree at the original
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
