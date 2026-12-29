# Step: write the rubric

The rubric decides the verdict. It has **general criteria** for the work type (cited industry
standards, reused across runs) and **task criteria** (one or more per acceptance criterion).
Pass/fail checks (A/B) score 0 or 7, metric checks (M) score 0-7 from a measured number, and H
criteria receive advisory ratings from the independent evaluator. After the plan is approved,
`STAKES lock-rubric` validates it and locks its fingerprint with the brief; any later change to
either makes scoring fail.

## 1. General criteria

`STAKES saved-rubric --work-type <type> --profile "<professional and specialty>"` tells you
whether the user has approved general criteria for this profile and deliverable type before.
Use a sufficiently specific profile for the specialty and jurisdiction; do not reuse, for example,
a UX research rubric for an attorney merely because both deliver documents.

- **Saved:** copy its criteria into this run's rubric with titles, levels, weights, anchors, points and
  sources unchanged. Saved criteria carry no `check` command, because commands belong to one
  repository: write a `check` for this repository's toolchain for every A/B/M criterion.
- **Not saved, but `builtin` is present:** Stakes ships general criteria for this profile. Copy
  them unchanged as for a saved rubric, writing a `check` for every A/B/M criterion. The
  measurement reviewer also confirms they fit this task. The user approves them the first time;
  Stakes saves them after the rubric locks so later runs reuse them. For the shipped Blog writer rubric,
  write each check as `python "<skill folder>/scripts/blog_check.py" <post> --check <criterion id>`
  (A) or `--metric <criterion id>` (M). Shipped code metrics name their `code_metrics.py` command in
  the title; see section 4.
- **Neither:** research and draft them for the selected profile from current, authoritative
  sources (standards bodies, widely used engineering guides, the project's own conventions). The
  measurement reviewer also checks source validity and coverage. The user approves them the first
  time.

Each general criterion cites `sources` with title, https URL and the date you fetched it. Cover
quality, completeness and the profession's responsibilities, including risks and blind spots
suited to the task; don't import software criteria into unrelated work.

For coding work, add any dimensions from [coding-profile.md](coding-profile.md) that the saved or
shipped criteria miss. Changing saved criteria asks the user to approve them again, so add rather
than silently weaken.

If current sources cannot be fetched and cited, say so in your reply. Never invent authority.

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
- Don't add `gate` yourself: every failed check already blocks retention and gets one correction
  attempt. Keep it when copying shipped or saved criteria that carry it.
- Checks run in the worktree on the host, not in a sandbox; the user's plan approval covers
  running them. They must be safe to run again (a check the machine slept through reruns), and
  they must not change tracked files or publish: a check that changes tracked files (for example a
  formatter not in its check-only mode) fails, because it did not check the attempt as committed.
  The worktree is reset after every check. They receive `STAKES_PACKET` (the attempt's packet folder),
  `STAKES_RUN`, `STAKES_BASE` (the commit the run started from), and `STAKES_CHECKS` (the
  protected per-run check files). Use Windows PowerShell on Windows and `sh` on
  POSIX. Write every check for that shell; Stakes parses each command with the selected shell before
  locking the rubric, without executing it. Prefer the project's own test and lint commands. A check
  may run for up to 900 seconds unless the criterion sets `timeout`.
- Nobody may weaken a check after locking, and the doer never edits one. Reviewers examine the
  checks, including whether the doer could pass them without doing the work.
- Write checks for the work's real shape. A check that limits which files may change, or what the
  deliverable may link to, must allow what the deliverable legitimately needs, such as local images
  or assets a document links to. The measurement review looks for this.
- Where meaningful checks do not exist, write new check scripts and calibration data under
  `paths.checks`, never in the worktree or `private/`. Reference files through `STAKES_CHECKS` in
  each check command. Keep hidden scenarios in `paths.checks/hidden`; the doer and reviewers cannot
  read or change these protected files. Their contents are fingerprinted at preflight and lock, and
  any later change stops scoring. The doer can't run these checks; they run only at scoring.
  Describe each custom check's intent in its criterion, give the measurement reviewer the script
  contents in its prompt (reviewers can't read `paths.checks`), and test each script yourself
  against known-good and known-bad examples. If a check depends on a script not yet
  present at the original base, disclose the expected preflight failure and verify the script after
  it is created; do not treat a missing script as a passing check.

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
  complex. Needs `pip install lizard`; list the install in the plan's commands, where approving the
  plan approves it.
- `... duplication`: % of added code lines in a block of 10+ lines repeated elsewhere.
- `... warnings -- <linter command>`: diagnostics on added lines only, for linters, type checkers
  and SAST tools that print `path:line` or `path(line,col)`.
- `... todo`: TODO, FIXME, HACK or XXX markers added.

Use the project's own tools for anything else measurable: benchmark latency against a baseline
recorded in preflight, bundle size, query counts. A number is only worth scoring if improving it
improves the deliverable. Gaming it (deleting tests to raise coverage, splitting a function only to
lower its complexity, suppressing a warning instead of fixing it) fails the attempt: Stakes lists
such changes for the evaluator, which rules on each.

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

## 6. Approval, preflight and lock

You don't present anything. The router runs `STAKES present-rubric`, which records the user's
approval itself when the general criteria match ones they approved before, and otherwise shows the
rubric for their reply. The brief remains an internal contract; expose its requirements through
task criteria in the rubric, not by showing `brief.md`. Changes come back to you; revise and re-review.

After the plan is approved the router runs `STAKES preflight-checks`, which rehearses the checks
on a disposable worktree at the original base and reports output without scoring. An expected
failing test is not a broken check. A missing command, dependency, invalid argument or timeout
is: when the router sends one back, fix the `check` or `timeout` only. After the user approves
the rubric, criteria, weights, anchors and points change only at the user's request, and only
until they approve the plan. A check for a new file or behavior may only become meaningful after
implementation; don't weaken the bar to make the baseline pass.
