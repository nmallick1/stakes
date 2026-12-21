# Step: restate the requirement as a brief

The user's request is often a stream of thought. Before any plan or rubric, turn it into
`brief.md` in the run folder. The confirmed brief, not the raw request, is the contract: it seeds
the rubric's task criteria, the plan, and the scoring packet. `raw.md` keeps the original.

## Rules

- **Nothing asked for is dropped or deferred.** Every ask in `raw.md` becomes a requirement `R-n`
  that maps to at least one acceptance criterion. The script checks the mapping.
- **Propose what a senior practitioner would add** for this particular task and profession,
  including relevant risks, edge cases and verification. Mark these `(added)`; the user may
  reject them.
- **Every acceptance criterion is testable**: a condition someone can check, plus `Verify:` saying
  how. Words like fast, robust, secure, simple, user-friendly need a number or a concrete test.
- **Conflicts and impossibilities are the user's call.** Write them as `(blocking)` open questions
  with the options and trade-offs. Non-blocking unknowns become assumptions.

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
- AC-4 (added): <what a senior engineer would add>. Verify: <...>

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

1. Start the intake, write `brief.md`, and run `STAKES check-brief --run <id>`; fix structural
   errors. Unanswered blocking questions must be resolved with **Pending user responses** before
   the brief can pass its checks.
2. A `reviewer` with the role "blind spots" compares `raw.md` with `brief.md`: anything dropped,
   anything weakened, anything a senior engineer would add.
3. Resolve blocking questions, rerun the check, then run `STAKES present-brief --run <id>`, show the complete brief,
   then list the proposed `(added)` items separately under "Beyond what you asked", each with why
   it is worth doing, before choosing a profile, rubric or plan, and wait for a normal reply.
4. Interpret their reply in context. Only after clear approval, `STAKES confirm-brief --run <id>`;
   on requested changes, present the revised brief and wait again. Once attempts start the brief is
   fixed; a changed requirement needs a new run, so scores stay comparable.
