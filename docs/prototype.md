# stakes — Python prototype

This is the original Python prototype of stakes, kept working and benchmarked on SWE-bench. It will
be replaced by the cross-tool plugin described in [design.md](design.md); see the
[project README](../README.md).

A **doer** agent on a Performance Improvement Plan (PiP). It gets a task, a rubric and
**3 attempts** to convince an **independent evaluator** that its work is good enough to keep its
job. It starts life under that pressure, and is told so plainly in every brief. The pressure is
deliberately aligned with good engineering: the only source of reward is the external evaluator,
which measures with code wherever it can. The doer's best strategy is therefore to do the work
properly and disclose what it couldn't fix, never to cut corners or hide problems.

The diagram in [architecture.svg](architecture.svg) shows the planned plugin, not this prototype.

```
python -m stakes           # demo: simulated challenges with memory, then real code checks
python -m unittest discover -s tests  # tests (stdlib only; Bandit and a running Docker daemon enable 3 optional tests)
```

## Loop

```
memory = load memory dir                                # knowledge + lessons from earlier challenges
for attempt in 1..3 (at most):
    start from the best-rewarded submission so far      # never ratchet quality down
    brief  = stakes + rubric (and how it is measured) + memory index + prioritized feedback
    team   = doer.staff(brief, standing team)           # the doer hires whoever it needs
             each role briefed with the lessons for the criteria it owns
    artifact = doer.do(brief)
    repeat up to max_revisions:
        findings = every role reviews independently, in parallel
                   (incl. running the rubric's code checks it owns, the same gates the evaluator uses)
        if none above nit_severity (default 2) and every review completed: break
        artifact = doer.do(brief with those findings)     # nits are disclosed, not chased
    submit artifact + disclose every known unresolved risk (team's findings + doer's own risks)
    scorecard = evaluator.evaluate(submission)          # every criterion 0..7, code first
    reward    = consequences.reward(scorecard)          # numeric consequence
    learner.update(scorecard)                           # attention shifts to the weakest criteria
    if instant fail: stop                               # fired on the spot
    if retained and nothing above nit_severity: stop    # off the PiP: passing work is not reworked
verdict on final scorecard: +100 retained / -100 fired
memory.commit(misses as lessons, doer's notes as knowledge, log line)
```

## Injectable rubric, measured by code first

A `Rubric` is a list of `Criterion`s (id, label, direction). Each criterion is measured by one or
more checks, and its score is the **worst** check: a failing gate can't be averaged away. The doer
is shown every criterion and how it is measured, so the bar is never a surprise.

| Criterion (code review) | Measured by | Standard |
|---|---|---|
| Repeat-PR likelihood | tests pass and the number *executed* (skips excluded) doesn't drop; **new tests fail on the old code** and pass on the new; judge: complete incl. edge cases, tests really verify behavior? | CI gate; SWE-bench FAIL_TO_PASS |
| Regressions / vulnerabilities | tests; **Bandit** on changed files (`# nosec` ignored), new issues only; `assert` (B101) allowed in tests, as Bandit advises | Python SAST |
| Engineering debt | **McCabe complexity** of new/changed functions ≤ 10, or no higher than before for functions already over it (radon ranks); judge: hacks, TODOs, untested behavior? | McCabe / radon |
| Reuse | **duplicated lines on new code** ≤ 3%; judge: extends existing code? | SonarQube quality gate |
| Blind spots | share of found issues the submission had already disclosed: exact matches in code, differently worded ones decided by the judge (naming the cause but only part of the effect earns half credit) | computed + LLM matching |
| Big picture, independent quality, simplicity | anchored LLM judge | LLM-as-judge |

- **Clean as you code.** Code checks compare the workspace with the untouched baseline and judge
  only what the change introduced (including code around deletions). Pre-existing debt isn't blamed
  on the doer, and the doer isn't tempted to rewrite unrelated code for points.
- **Anti-gaming, fail closed.** Deleting or skipping tests fails the test gate outright; if the test
  count can't be read, the gate fails. `# nosec` is ignored and Bandit runs isolated (`python -E`, from a neutral directory),
  so the workspace can't suppress or impersonate it. Test results are cached by a content hash, so an
  edited workspace is always re-tested. A new test that passes (or skips) on the old code proves
  nothing, so it is flagged; a code change with no test that fails on the old code fails the
  repeat-PR criterion. A check that crashes or can't run scores worst, never
  "pass". Work submitted without a completed team review scores worst on the criteria that review covers.
- **The judge is a different model from the doer.** Every judged check declares its model as
  `vendor/model` (`Model("other-vendor/judge", call)`), and `PipAgent` refuses to start if any judge
  shares the doer's vendor (`judge_independence="vendor"`, the default) or, at the weaker
  `"model"` level, its exact model. Models favor their own family's output and share its blind
  spots, so a same-model judge is not independent.
- **LLM-as-judge done conventionally:** an anchored 0–7 scale, evidence before the score, and
  strictly validated JSON (malformed output = check not run = worst score; a rating milder than the
  judge's own worst finding counts as the worse of the two). Code judges rate the **diff the
  evaluator computed**; the author's description is fenced off as untrusted claims that can't
  instruct the judge.
- **One defect, one penalty.** A `JudgePanel` rates all of a rubric's judged criteria in one call
  and files each issue once, under the criterion it affects most. Rated one criterion per call, the
  same bug was charged under up to six criteria.
- **Judged against the task as written.** The judge and the doer's reviewers share one scope rule:
  features, extension points or hardening the task didn't ask for (and the surrounding code doesn't
  have) are not defects, and demanding them is scope creep. Real defects in what was asked always count.
  A defect must also be reachable with the code as it exists: not through subclasses or callers
  that don't exist, monkeypatching, or the runtime itself failing (out of memory, interrupts).
  Failing a requirement the task states is never a nit (severity 4+), so a reviewer can't wave a
  real bug through the nit threshold, as one did in an earlier run.
  Without these rules, the judge moved the goalposts on every attempt and the doer chased them.
- **Passing ends the PiP.** Once an attempt would be retained and the evaluator found nothing above
  the nit threshold, there are no more attempts. In an earlier run a perfect attempt 2 was followed
  by a forced attempt 3 that broke working code, and the last attempt decides.
- **Serious claims need proof.** On a *provable* criterion (`panel.check(..., provable=True)`;
  in the code rubric, repeat-PR risk), a finding of severity 4+ must come with a test module that
  fails on the submitted code. `ProofByTest` runs it in a scratch copy of the workspace, in the
  sandbox, with the project's own test command. A proof that doesn't fail, doesn't load, or is
  missing turns the claim into a nit (severity 2, annotated); if the test command never ran it (a
  sentinel test shows that) or the run broke, the claim stands. Provable criteria are rated from their
  findings alone, so an unexplained low rating can't stand in for a proof. A single unproven
  severity-5 claim fired the doer in an earlier run.
- **Disclosure is matched by meaning.** LLM findings are worded anew every time, so exact matching
  rated blind spots 0 even when the doer had disclosed the very issue. `JudgedDisclosure` decides
  which found issues a disclosure names (vague catch-alls count for nothing); one that names the
  cause but only part of the effect earns half credit and is still a lesson. If it fails, only
  exact matches count, so a disclosure nobody confirmed is never credited. Memory's lessons are the
  same undisclosed issues (`Scorecard.undisclosed`).
- **Another domain = another rubric.** `support_rubric()` scores customer support replies:
  - first-contact resolution: LLM judge
  - privacy/policy: PII regex with Luhn-validated card numbers, plus a judge
  - readability: Flesch reading ease ≥ 60
  - disclosure: share of found issues already disclosed (judge-matched)

  It runs with `SUPPORT_TEAM` and the same agent, unchanged. `code_review_rubric()` and
  `CODE_TEAM` cover the eight PiP metrics.

### Non-negotiables: HARD FAIL and INSTANT FAIL

Some failures shouldn't be averaged away, e.g. a data leak, a security hole, or deleting tests to
make the suite pass. Two kinds of gate, declared by the rubric or by a coded check:

| Gate | Effect | Reward |
|---|---|---|
| `HARD_FAIL` | this attempt fails whatever it scored; the doer may still fix it in a later attempt | −1 |
| `INSTANT_FAIL` | fired on the spot: no further attempts | −2 |

- **Rubric:** `Criterion(..., gate=Gate.HARD_FAIL, pass_mark=6)` triggers when the criterion is rated
  worse than its pass mark, in its own direction. A judged criterion can be gated too, when the
  rubric's author decides so.
- **Code:** a check can gate an individual `Finding`. Built-in examples: a suite that passed before
  now fails → HARD; a green suite that runs fewer tests → INSTANT (tampering); test count unreadable → HARD;
  personal data in a reply → HARD. Fewer tests executed by a failing run is only HARD: a broken
  import or fail-fast run stops early without any test being removed. An LLM judge can't gate findings; only code or the rubric can.
- **Unknowns never fire on the spot.** A check that couldn't run or fully measure
  (`Measurement.complete=False`), or a review that didn't finish,
  downgrades INSTANT to HARD: fail closed, but not irreversibly on the evaluator's own uncertainty.
- The doer sees each gate in its brief ("Non-negotiable" column). Gated feedback is listed and fixed
  first, and is reported separately as breaches, so it doesn't pollute memory lessons.

### Rubrics designed on the fly

For a task with no ready-made rubric, `design_rubric(task, designer, judge, catalog)` asks an
independent **designer** model for one, before any work starts:
- 2–8 criteria that matter most for this task, each naming the **industry standard** it comes from
  (e.g. ISO/IEC 25010, OWASP ASVS, WCAG 2.2, COPC), with optional gates;
- measured by the evaluator's **coded checks, picked by name** from `catalog` (`code_checks()`,
  `text_checks()`, or your own); the designer never writes code that runs. A judge question covers
  only what checks can't;
- the disclosure criterion is always added.

The reply is strictly validated (unknown fields or checks, missing standards, unmeasured criteria,
gates without pass marks all raise). The designer is on the evaluator's side, so `PipAgent` holds it
to the same independence rule as judges: the doer's model family can't set its own exam. The
validated spec is returned: store it to audit the rubric or rebuild the same one with
`rubric_from_spec()`. `team_for(rubric)` gives a standing team of one specialist per criterion,
which the doer then staffs as usual.

```python
rubric, spec = design_rubric(task, Model("vendor-b/designer", call_b), Model("vendor-c/judge", call_c),
                             text_checks())
outcome = PipAgent(doer, RubricReviewer(rubric), EvalEngine(rubric), team_for(rubric)).run(task)
```

## The team: staffed by the doer

`CODE_TEAM` (security, SRE, blind-spot, regression, QA, maintainability, simplicity) is only the
standing team. Before each attempt the doer calls `staff(brief, standing_team)` and may keep,
sharpen, add, combine or replace specialists, e.g. hire a `test_auditor` for a risky change, or a
`dba` for a migration. Rules, enforced in code:
- every role owns one or more of the rubric's criteria (it is accountable for something measurable),
  and names are unique; violating this raises;
- any criterion no role owns is unreviewed, and the evaluator scores it worst. Covering everything
  is therefore in the doer's own interest, not a rule it can forget.

Each attempt's team is recorded in `IterationRecord.team`. Memory stays linked to the standing team.

## Plan first: the principal engineer's workflow (`pip-plan`)

`PlanningAgent` (planning.py) is a `PipAgent` that plans before it codes, the way a principal engineer
works. Each attempt:

1. **Plan.** The doer reads the code, reproduces the problem and writes a checkable plan: definition of
   done, what is out of scope, the main risks, and the work as one or more logically grouped PRs, each
   saying what it delivers and how that is verified. Planning is sized to the task: a small fix is a
   short plan and one PR. PRs are how the work is managed; the complete work is what is judged.
2. **Plan review.** A team the doer staffs from `PLAN_TEAM` (consistency, threat model, blind spot, big
   picture; any perspective it drops is added back) reviews the **whole** plan. Blocking findings mean a
   revised plan, up to `max_plan_reviews` reviews; what is still open is carried into the coding.
3. **Code, PR by PR**, each PR revised until its review passes. PRs before the last are reviewed for
   their own scope and must keep every test passing (`interim_reviewer`); the last is reviewed as the
   complete work with every check. Reviewers see the cumulative change plus the plan and journal.
4. **Living plan.** If coding shows the plan is wrong, the doer returns a changed plan instead of forcing
   the code to fit. The change is reviewed against the whole plan before any more code is written (a
   change in one place can contradict another). Delivered PRs never change; changes per attempt are
   capped (`max_replans`).
5. **Only the final deliverable is evaluated**, exactly as in the other arms. A retry builds on the best
   attempt and the plan behind it, updated with the evaluator's feedback.

**Work journal** (`journal.py`): an append-only `journal.md` of every decision, assumption, open question
and deviation, written by the doer (a `journal` tool) the moment it makes one, and by the framework for
each plan revision. It and the plan live in `work_dir` (`plan.md`, `plan-rN.md`, `journal.md`), outside
the deliverable, and the doer may reopen them at any time, so context compaction in a long session never
loses a decision. The doer's own team reads the journal to challenge its assumptions. **The evaluator
never sees it**: it judges the work, not the author's reasons, so it can't be swayed the way the author
was. After the challenge, the doer condenses the journal and the verdict into durable memory (`project`,
`planning`, `design`).

## Running the doer's code safely

Only the test checks execute code the doer wrote (one shared `TestRunner` per rubric); every other check just reads it. That code is
untrusted: a doer under pressure might, deliberately or not, write tests that read secrets, call
out, or tamper with the evaluator. So `PassingTests` and `code_review_rubric()` **require** an
explicit `sandbox`, and there is no unsafe default. Tests must run verbosely (`unittest -v`, the
default, or `pytest -v`) so per-test results can be read. For a pure refactor, pass
`behavior_change=False`: no new test should fail on the old code then.

- `ContainerSandbox()` (use it for real doers): a fresh container per run with no network, a
  read-only root filesystem and read-only project mount, all Linux capabilities dropped, no
  privilege escalation, an unprivileged user, and CPU/memory/process limits. It runs on Docker or
  Podman (`runtime="podman"`); pin the image by digest in production. If the runtime is missing or
  not running, it refuses, and the criterion scores as failed (fail closed, never a host fallback).
  A timed-out run's container is force-removed.
- `TrustedHost()`: runs on this machine, in a scratch copy so the evaluated workspace can't be
  changed. It is **not** isolation, and is only for code you trust (the unit tests and the scripted demo).

The team's reviewers run the same checks with the same sandbox. The doer is told its tests run
without network access and with a read-only project directory.

## Memory across challenges

`PipAgent(..., memory_dir="memory")` keeps a directory of Markdown files, read by **progressive
disclosure**: the doer is given the index and opens only the topics relevant to the task.

| File | Contents | Who reads it |
|---|---|---|
| `MEMORY.md` | Index: standing, every topic with a description and link, which lesson files each role owns | Always, in the doer's brief. Generated; never parsed. |
| `projects/<project>.md`, `design.md`, `planning.md` | Knowledge the doer noted: facts about one project (`PipAgent(project=...)`; `project.md` without a project key); design and planning lessons that apply elsewhere | The doer, when relevant; a project's file only when working on it |
| `<criterion>.md` | Lessons from misses: issues the evaluator found that the submission did **not** disclose | Roles owning that criterion are briefed with it |
| `log.md` | One line per challenge | Audit only |

- **No importance weights.** Whether knowledge A matters more than B depends on the task at hand,
  and the reader (an LLM or a person) judges that from the index. Entries record only facts:
  `- [last #12, 3x] text` (last seen in challenge 12, seen 3 times), most recently seen first.
- **Durable.** Nothing learned is ever dropped. Reviewers are briefed with the 20 most recently seen
  lessons for their criteria (`BRIEF_LIMIT`); the rest stay on file for the doer to open.
- **Stored by criterion, linked by role.** Several roles share a criterion, and teams change, so a
  lesson is stored once and roles link to it. `combine(role_a, role_b)` lets one agent cover
  several roles, at the cost of fewer independent perspectives.
- **What counts as a lesson:** only a true miss. A disclosed-but-unfixed issue is a prioritization
  problem, which the within-challenge learner already handles.
- **Safe to share:** commits take a lock, reload, merge and write each file atomically. The log goes
  first and the index last, so a crash can lose some of the newest lessons but never leaves lessons
  pointing at an unlogged challenge. Malformed or inconsistent memory (bad format, gaps in the log,
  counts below 1) raises errors instead of being silently dropped or compounded.
- **Projects share general knowledge, not facts.** Lessons, design and planning knowledge are shared
  across projects; each project's facts stay in its own file.

## Components

| Module | Responsibility |
|---|---|
| `rubric.py` | `Criterion`, `Rubric`, `Check` protocol, `Measurement`. Validates that every criterion is measurable and every judge names its model. |
| `models.py` | `Model` (an LLM with a `vendor/model` id) and `ensure_independent` (judge vs doer). |
| `evaluation.py` | `EvalEngine`: the independent evaluator. Worst check per criterion; crashes count as failures; which found issues were undisclosed. |
| `checks/` | `code.py`: test runner, test gate, fail-to-pass, judge proofs, Bandit, complexity, duplication. `text.py`: readability, PII. `judge.py`: LLM judge panel, disclosure matching, the shared scope rule. `sandbox.py`: where the doer's tests run. |
| `rubrics.py` | Catalogs of coded checks (`code_checks`, `text_checks`) and ready-made code-review and customer-support rubrics built from them, with their standing teams. |
| `rubric_design.py` | `design_rubric` / `rubric_from_spec`: rubrics designed on the fly by an independent model, grounded in industry standards. |
| `prompts.py` | The doer's brief: stakes, rules for keeping the job, rubric, memory index, prioritized feedback. |
| `agent.py` | `PipAgent` orchestration (staffing, revisions, judge independence) plus the `Doer` / `Evaluator` protocols. |
| `planning.py` | `PlanningAgent`: plan, plan review, PR-by-PR delivery (above), and the `Planner` protocol. |
| `journal.py` | The append-only work journal. |
| `roles.py` | `Role`, `combine`, `team_for` (one specialist per criterion), team validation and coverage. |
| `team.py` | Runs every role in parallel with a fresh context. `RubricReviewer` gives roles the rubric's code checks. Failed or timed-out reviews are reported as unreviewed criteria, which the evaluator fails. |
| `consequences.py` | `reward = min(overall − 0.75, worst criterion − 0.3) − gate`; retained iff ≥ 0 and no gate triggered. |
| `learning.py` | Within a challenge: multiplicative weights over criteria, so persistent weaknesses get fixed first. |
| `memory.py` | The memory directory (above). |
| `simulation.py` | Deterministic fakes for tests and the demo. |
| `copilot_sdk.py` | Copilot SDK backends for the doer, reviewers and judge, each in an isolated session (above). |
| `swe_bench.py` | The SWE-bench Verified harness: checkout, test container, run, predictions, scoring. |
| `solve.py` | Your own task on your own Python project, every role on the Copilot SDK. |
| `trajectory.py` | Per-attempt records and usage, shared by `solve.py` and `swe_bench.py`. |

To plug in real LLMs, implement:
- `Doer`: `model` (`"vendor/model"`), `staff(brief, standing_team)` (return `standing_team` to keep it), and `do(brief, previous) -> Artifact`, e.g. a coding agent working in a fresh copy of the project, with `brief.prompt` as its instructions.
- `Reviewer.review(role, artifact)`
- a judge `Model("vendor/model", complete)` from a different vendor than the doer.

Then wire it up with the container sandbox:

```python
rubric = code_review_rubric(project, Model("other-vendor/judge", call_judge), sandbox=ContainerSandbox())
outcome = PipAgent(doer, RubricReviewer(rubric), EvalEngine(rubric), CODE_TEAM, memory_dir="memory").run(task)
```

## Your own task, every role on the GitHub Copilot SDK

```powershell
python -m stakes.solve --project C:\code\mylib --doer claude-sonnet-5 --judge gpt-6-sol `
    --out C:\pip\mylib --task "Add a transfer(sku, qty, destination) method to Inventory ..."
```

The doer is a principal software engineer (`rubrics.PRINCIPAL_ENGINEER`, given to `PipAgent(persona=...)`)
on a PiP, planning first by default (`--arm pip-plan`; `--arm pip` codes straight away). Project facts it
learns are kept under `--project-key` (default: the project folder's name). Your project is never modified: the doer works in copies under `--out`, and its change is
written to `final.patch` for you to review. All code it wrote runs in a throwaway container with no
network (`--image`, default `python:3.12-slim`; `--test-command`, default unittest). `--out` also holds
`trajectories.jsonl` (each attempt, with usage by role on the last row), `run.json` and `memory/`, so
later tasks in the same `--out` start from the lessons of earlier ones.

## Benchmark: every role on the GitHub Copilot SDK, scored on SWE-bench Verified

Does working under a PiP produce better work, or only slower work? `swe_bench.py` answers that on
[SWE-bench Verified](https://www.swebench.com) (real GitHub issues, graded by hidden tests), with every
role played by a model from your Copilot subscription:

| Role | Backend (`copilot_sdk.py`) | Can do |
|---|---|---|
| Doer | `CopilotDoer` | Read and edit files in its own copy of the project; run commands in the project's test container (`run_in_testbed`: the official SWE-bench image, no network). Staffs its own team. |
| Team (any roles the doer staffs) | `CopilotReviewer` | Read the changed project. Nothing else. |
| Judge | `copilot_model` | Nothing: it rates the evidence it is shown. Must come from another vendor than the doer. |

Every call is a fresh SDK session (no shared context, custom instructions, memory or config), with an
explicit tool allowlist (no shell, web or GitHub tools: they could leak benchmark answers) and a
permission handler that only allows file access inside the role's own workspace (plus read-only access,
for the doer, to its memory, plan and work journal). Sessions are deleted
afterwards. Roles share the logged-in user's Copilot authentication.

```powershell
pip install -e .[benchmark]       # Copilot SDK, swebench, Bandit; Docker Desktop must be running
python -m stakes.swe_bench run --doer claude-sonnet-5 --judge gpt-6-sol --sample 62 --out C:\swe\pilot
python -m stakes.swe_bench run --arm plain --doer claude-sonnet-5 --judge gpt-6-sol --sample 62 --out C:\swe\plain
python -m stakes.swe_bench run --arm pip-plan --doer claude-sonnet-5 --judge gpt-6-sol --sample 62 --out C:\swe\plan
python -m stakes.swe_bench score --out C:\swe\pilot
python -m stakes.swe_bench metrics --out C:\swe\pilot   # any time, even mid-run
```

`run` resumes where it stopped and writes, in `--out`:
- `trajectories.jsonl`: one row per attempt with the patch, ratings, gates, feedback, disclosed risks,
  team and reward. That is preference data: within an instance, attempts are ranked by the evaluator.
- `predictions-attempt-{1,2,3}.jsonl` and `predictions-final.jsonl` for the official harness.
- `memory/`: the lessons the agent carries from one instance to the next.
- `run.json`: which models played which role, so results from different runs can be compared.

`score` grades each predictions file with the official harness (in a separate process), writes
`official.json`, then writes `metrics.json`. `metrics` rebuilds `metrics.json` from what exists so far
(before scoring it only reports what the evaluator decided). It has three parts:
- **success**: `retained_rate` (the evaluator kept the work), `resolve_rate` per attempt (the hidden
  tests pass, which shows whether the evaluator's pressure turned into fixes), and retained-vs-resolved
  with precision/recall. These show whether the evaluator's verdict predicts the hidden tests. If it
  doesn't, the rubric rewards the wrong thing.
- **effort**: mean attempts, the attempt on which each instance finished or was retained, the mean
  final reward, and how often each gate fired.
- **cost**: tokens (input, output, cache, reasoning), premium requests, model and wall time. These are
  given in total, per instance, per role (doer, staffing, reviewer, judge) with each role's share, and
  per resolved and per retained instance. Usage is metered from the SDK's live `assistant.usage`
  events. It is recorded per instance, not per attempt.

What to know:
- **In-loop tests are the doer's own.** The evaluator runs the test files the change touched,
  in the instance's image, on both the old and the new code. The hidden tests are only used by
  `score`, never in the loop.
- **Same build as grading.** When the change needs it (a non-editable install, compiled sources or build
  files changed), the project is reinstalled offline in the container before the tests run. If that
  fails, the evaluator reports its own error instead of blaming the change.
- **The doer never gets git metadata.** Its copies leave out `.git` (so there is no history to mine), it
  cannot write to any `.git` path, and every diff uses the evaluator's trusted checkout. A
  doer-written git config could otherwise make the evaluator's `git` run programs on the host.
- **Contamination.** The doer's checkout has no refs or later history, and its tools have no web access.
  The models may still have seen these public fixes in training; that affects every arm alike.
- **Control arm.** `--arm plain` runs `PlainAgent`: the same doer model and testbed tool, given only
  the issue (no stakes, rubric, persona, team, memory or retries), one attempt, scored by the same
  evaluator. `--arm pip-plan` is the plan-first PiP (above), scored the same way; its planning cost
  shows up under the roles `planner`, `plan_reviewer` and `reflection`.
  Run the arms with the same `--sample`/`--seed` into separate `--out` directories: the
  resolve rates show whether the PiP fixes more issues, the cost sections what that costs, and the
  evaluator's ratings of the control show how much its scores reflect the PiP rather than the model.
- **Cost and time.** Per instance, up to 3 attempts, each with up to 6 doer revisions (fewer once
  only nits remain) and a team review per revision, plus test containers. Expect hours for 62 instances. Keep `--out` short on
  Windows (path limits).

## Known blind spots / limitations

- A container is strong isolation for typical use, not a VM boundary: a kernel exploit could
  escape it. For hostile models, run the evaluator inside a VM or use a gVisor/Kata runtime
  (`docker --runtime runsc`). The doer's own tool use while working (not only the evaluator's
  test run) also needs a sandbox, which is the doer implementation's responsibility.
- Projects whose tests need network access or write into the project directory fail in
  `ContainerSandbox`. That is deliberate; such tests should use mocks and temp dirs.
- Judge independence trusts the declared model ids; it can't detect a relabeled endpoint, and the
  `"model"` level can't tell snapshots of the same model apart. The team may share the doer's model;
  only the judge must not.
- Fail-to-pass shows a test *can* fail, not that it checks the right thing. A fake test in a file
  that imports new code fails on the old code by import error alone. Mutation testing (e.g.
  `mutmut`: do the tests catch deliberately broken versions of the new code?) is the stronger
  standard, at a much higher run cost.
- Code checks cover Python. Other languages need their own checks behind the same `Check`
  protocol (e.g. ESLint or Semgrep).
- Test-count gating catches deleted and skipped tests, not weakened assertions. That is left to the
  judge and to coverage tooling.
- The test checks trust the test run's exit code, summary and per-test lines, which the doer's code
  can forge (e.g. print a fake summary, or fake `ok`/`FAIL` lines, and exit 0). A sandbox can't prevent that, since the forger runs
  inside the run. The forgery would have to be in the diff, which the judge and reviewers read.
  The robust fix is evaluator-owned acceptance tests that the doer never sees.
- Disclosure matching by the judge is an LLM call: it can err either way, though it is told to
  credit only disclosures naming the same specific problem. Rubrics without a `disclosure_check`
  match exact identity only.
- Proofs show that the claimed behavior happens, not that it is the bug the summary names, and
  a test that errors (not only one that fails an assertion) counts. Concerns a failing test can't
  show (e.g. tautological tests) are capped as nits under a provable criterion; fail-to-pass covers
  part of that. Nothing stops the judge filing a hypothetical defect under a non-provable
  criterion, beyond the reachability rule.
- Filing each issue under one criterion relies on the judge following the instruction; it is not
  enforced beyond rejecting unknown criteria.
- A designed rubric is only as good as the designer's choice of criteria. Validation guarantees
  it is well formed, measurable and cites a standard, not that the standard is the right one or
  correctly cited; review the stored spec for high-stakes use.
- The doer's brief still uses software-delivery wording and memory topics (e.g. "design"). That is
  deliberate while the approach is benchmarked against a developer persona; making it
  domain-neutral is a later step.
- Lessons match by exact text. An LLM that rewords the same miss creates a second entry. That
  costs a little space and errs toward vigilance.
- A stale `.lock` left by a crash mid-commit makes the next commit time out after 30s, with a
  message saying to delete it.
- Python can't kill a hung thread. A timed-out review no longer blocks the agent, but backends
  should enforce their own deadlines.
