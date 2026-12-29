# Step: plan and review

The plan is the human-reviewable contract for how the approved rubric will be delivered, and the
user's last approval. Write it so they can approve it in one read and never need to come back:
foresee what the work will run into, decide what an expert can decide, and say so plainly. Write it
to `paths.plan`.

## Required sections

Code checks the section headings and the labeled lines below, so keep them exactly, and run
`STAKES check-plan --run <id>` before replying.

- `## Summary`: what will be delivered and how, in a few lines.
- `## Scope Changes`, presented right after the summary:
  - `Beyond the request:` every item the plan delivers beyond the user's own requirements: the
    brief's `(added)` criteria and any further expansion the plan needs, such as changing shared
    code, migrating callers or fixing an adjacent defect, each with its reason.
  - `Not delivered:` anything requested that will not be delivered.
  - Write `None` when a list is empty.
- `## Risks and Changes Ahead`: what the work is likely to run into and how the plan handles each:
  code or behavior it will have to change beyond the obvious, dependencies, migrations, data,
  compatibility, security, rollout, and what could make it fail. Most likely and most damaging
  first.
- `## Decisions Made for You`: a table of every choice the user didn't make but the work needs
  (naming, format, library, structure, defaults, trade-offs), with the option chosen, why, and the
  main alternative. Choose as an informed expert would for this repository and user: follow the
  repository's conventions, call out where you'd deviate and why, and prefer the reversible option
  when evidence is thin. Include every `(blocking)` question from the brief with its `Default:` or
  `Answer:`. The user scans this table instead of answering questions.
- `## Evidence and Verification`, with `Current behavior:` and `End-to-end verification:` lines
  (see below).
- `## Detailed Plan`: the full scope, deliverables, approach, alternatives, trade-offs, reuse, edge
  cases, checks and AC mapping, plus the delivery units.
- `## Commands`: what you expect to run on the host and why: installs, builds, tests, local
  servers, deployments to the approved environment, and the rubric's checks. Group them; exact
  arguments can follow later. The router adds a line that approving the plan also approves running
  further commands within the scope of this work.
- `## Independent Review`: reviewers, findings and resolutions, and the system-design assessment or
  why none was needed. Quote findings of severity 5 or more word for word. A placeholder such as
  `Pending` is only for a draft; complete this section before returning the plan to the router.

## Evidence and Verification

Before planning, establish how things work today from the source of truth, not documentation alone
(see [professional-baseline.md](professional-baseline.md)).

- `Current behavior:` what you examined, such as code and telemetry, and what it showed, including
  any documentation that disagreed.
- `End-to-end verification:` where and how the result will be used as its audience would. For
  deployment, name the isolated environment and the access or credentials you need from the user.

Fill in both; neither is optional for you. If the user has waived end-to-end verification, write
`Waived by user: <their own words>` and call the waiver out when presenting the plan (procedure in
[attempts.md](attempts.md)). Plan reviewers check this section.

## Delivery units

Decide whether one manageable unit or several logically grouped units would make delivery and review
easier. Choose units that suit the profession and task: PRs for development, a research plan and
findings report for UX, a case analysis and supporting evidence for legal work, an itinerary and
reservation details for travel planning. These are examples, not required splits.

Explain the choice. For a split, give each unit's purpose, deliverables, acceptance criteria,
dependencies, order and verification. The whole requested scope stays in this run: units are
delivery groups, not permission to defer work.

## Review team and system-design assessment

Assemble a team of independent `reviewer` subagents, each in a fresh context with one dedicated
focus, to examine the whole plan including the proposed grouping. You remain accountable. Start
each on the model your instructions name, a model other than yours when one is offered. If
independent subagents are unavailable, say so in your reply rather than reviewing your own plan.

Choose the perspectives the task's real risk warrants from security, architecture, QA, blind spots,
an advocate for the user's desired outcome and an adversary challenging assumptions, adapted to the
profession. Always include blind spots and the advocate; a small, local change rarely needs more
than three. Ask them to look for risks the plan missed and decisions it left open or got wrong.

When the problem affects a system's architecture, integrations, data flows, operational behavior,
scale or other system-wide trade-offs, ask the architecture reviewer for a system-design assessment.
Scope it to the problem: relevant boundaries, interfaces and dependencies, alternatives, failure
modes, security, capacity, operations, migration and trade-offs, without imposing irrelevant
complexity. For non-coding work, give the equivalent whole-system assessment to a specialist suited
to the profession, covering people, processes, handoffs, dependencies, constraints, failure modes
and alternatives rather than software terms. If no assessment is warranted, record why. Record the
assessment, assumptions, evidence gaps, findings and resolutions under Independent Review.

## Iterate until the plan is sound

The user reviews the plan to add what only they know, not to find its holes. Acting on a plan with
a material gap produces substandard work, so keep improving it before you return:

1. Revise for the findings, then have the reviewers whose concerns the revision touched re-review
   the changed parts and their earlier findings, not the whole plan again. Repeat while material
   findings remain: a missed requirement, a wrong or risky decision, or a gap that would derail the
   work.
2. Stop when no material finding is left, or when a round doesn't reduce the number of open
   material findings. Then state the open points plainly in your reply; the user sees them with
   the plan. Don't spend rounds on nits.
3. Reply to the router; it presents the plan. When it returns with the user's changes, revise,
   re-review what changed materially, and reply again.
4. Don't bend the plan around the rubric. When the request, the user's change or a sound plan needs
   something a criterion or check doesn't allow (a file it won't let change, an asset it won't let
   the deliverable link to), name the criterion, what it blocks and the smallest revision that would
   allow it, in your reply under "Rubric changes needed". Plan for the revised rubric, not around
   it; the router has the user decide. Never change the rubric yourself.
5. Implement nothing until the router tells you the plan is approved. Once it is approved the plan
   and rubric are fixed; a different approach needs a new run.
