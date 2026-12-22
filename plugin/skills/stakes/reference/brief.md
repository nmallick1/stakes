# Step: restate the requirement as a brief

The user's request is often a stream of thought. Before any plan or rubric, turn it into
`brief.md` in the run folder. The confirmed brief, not the raw request, is the contract: it seeds
the rubric's task criteria, the plan, and the scoring packet. `raw.md` keeps the original.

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
- **Ask for what only the user can give.** If an acceptance criterion depends on the user's input
  (a takeaway, a number, an approver, a sample), make it an open question; don't assume it.
- **Conflicts and impossibilities are the user's call.** Write them as `(blocking)` open questions
  with the options and trade-offs. Say what the deliverable is under each option and keep every
  acceptance criterion true for each. Non-blocking unknowns become assumptions.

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
- (blocking) <question, with options and trade-offs>  Answer: <filled in after the user answers>
- <non-blocking question>
```

## Then

1. Read `STAKES memory-show --run <id>` for lessons that apply, then write the draft to
   `paths.brief` and run `STAKES check-brief --run <id>`. Fix structural errors.
2. Have a `reviewer` with the role "blind spots" compare `paths.raw` with the brief: anything
   dropped, anything weakened, anything a senior practitioner would add.
3. Resolve blocking questions through the skill's **Pending user responses**, since the brief
   cannot pass its checks while any is unanswered, and rerun the check.
4. Run `STAKES present-brief --run <id>` and show the complete brief. Then list the proposed
   `(added)` items under "Beyond the request" by ID, each with a one-line reason; the brief above
   already has their full text. Speak only to what has been decided: no profile is chosen yet, and
   tool limitations belong in the handoff unless they change what the user decides now. Wait for
   a normal reply before choosing a profile, rubric or plan.
5. Read the reply in context. Only after clear approval, run `STAKES confirm-brief --run <id>`; on
   requested changes, present the revised brief and wait again. Once attempts start the brief is
   fixed, so scores stay comparable; a changed requirement needs a new run.
