# Step: restate the requirement as a brief

The user's request is often a stream of thought. Before any plan or rubric, turn it into
`brief.md` in the run folder. The brief is an internal contract: it seeds the rubric's task criteria,
the plan and the scoring packet. `raw.md` keeps the original. The user sees the rubric and plan, not
the brief; make sure its requirements and acceptance criteria are represented in those artifacts.

## Rules

- **Nothing asked for is dropped or deferred.** Every ask in `raw.md` becomes a requirement `R-n`
  that maps to at least one acceptance criterion. The script checks the mapping.
- **Propose what a senior practitioner would add** for this particular task and profession,
  including relevant risks, edge cases and verification. Mark these `(added)`; the user may
  reject them. Choices the user didn't make, such as a format, naming or ordering, are `(added)`
  criteria or assumptions too, so the user sees them.
- **Every acceptance criterion is testable**: a condition someone can check, plus `Verify:` saying
  how. Words like fast, robust, secure, simple, user-friendly need a number or a concrete test.
- **Claims in the request are leads, not facts.** Numbers, causes and outcomes the user states
  ("cut it in half", "this caused the outage") get confirmed against real data. Ask what else
  changed at the same time that could explain them.
- **Decide what you can; propose what only the user can give.** If an acceptance criterion
  depends on the user's input (a takeaway, a number, an approver, a sample), or the request has a
  conflict or impossibility, write a `(blocking)` open question with the options, their trade-offs
  and a `Default:` you recommend and why. Keep every acceptance criterion true under the default.
  The user's approval accepts it; they change what they disagree with. Non-blocking unknowns become
  assumptions.

## Format

The section names and line forms below are checked by `STAKES check-brief`.

```markdown
# Brief: <short title>

## Goal
- <what and why, in one or two bullets>

## Users
- <who uses the result, and how>

## Deliverable
- <what the user gets: files, branch, document; how they use it>

## Requirements
- R-1: <one ask from the raw request, in plain words> -> AC-1, AC-2
- R-2: <next ask> -> AC-3

## Acceptance criteria
- AC-1: <measurable condition>. Verify: <test name, command, or section check>
- AC-2: <...>. Verify: <...>
- AC-3: <...>. Verify: <...>
- AC-4 (added): <what a senior practitioner would add>. Verify: <...>

## Quality bar
- Quality / reusability / simplicity / robustness / scalability / maintainability: what each means
  for this task, concretely enough for an independent reviewer to evaluate.

## Constraints
- <languages, platforms, compatibility, deadlines, things that must not change>

## Assumptions
- <non-blocking unknowns and the choice made>

## Open questions
- (blocking) <question, with options and trade-offs>  Default: <recommended option and why>
- <non-blocking question>
```

## Then

1. Write the draft to `paths.brief` and run `STAKES check-brief --run <id>`. Fix every error.
2. The blind-spots review in the rubric author's step 4 compares `paths.raw` with the brief; don't
   start a separate one.
3. Don't ask the user anything. The router shows the rubric and plan, not this file. For a blocking
   question, record the recommended choice as `Default:`; the router lists it with the rubric and
   the doer includes it in the plan's decisions. When the user's answer replaces a default, write
   it as `Answer:` on that line.
   Once the user approves the plan the brief is fixed so scores stay comparable; a changed
   requirement needs a new run. Before then, the user may change it; the router brings their change
   to you.
