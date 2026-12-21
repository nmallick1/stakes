---
name: stakes
description: When the user invokes /stakes or responds to a pending Stakes question, approval, or pause in the same conversation. Selects one accountable professional, independently reviews a plan for user approval, and evaluates up to two attempts using checks and an independent reviewer. Never pushes or opens PRs.
argument-hint: "<the work> | list | list all | resume <id> | restart <id> | delete <id> | feedback <id> <lesson> | memory"
---

# stakes

The user's request: **$ARGUMENTS**

## Setup

`STAKES` below means: run `scripts/stakes_run.py` from the folder this SKILL.md is in
(`${CLAUDE_SKILL_DIR}` in Claude Code) with Python 3.10 or newer, for example
`python "<skill folder>/scripts/stakes_run.py" list`. Use `python3` if `python` is missing or older.
If no Python 3.10+ exists, tell the user stakes needs it and stop. Every command prints JSON or text
and exits 1 with a message on failure. Never edit files under the stakes home folder (`~/.stakes`)
by hand, except the run files named below (`brief.md`, `private/*`, `rubric.json`, `handoff/*`).

## Route the request

| Request | Do |
| --- | --- |
| empty | Show each form from `argument-hint` with one line each, and stop. |
| `list` | `STAKES list` and show the output as is. |
| `list all` | `STAKES list --all` and show the output as is. |
| `resume <id>` | `STAKES resume --run <id>`, read the existing relevant files in `paths`, and continue at `next`. If a response is pending, show the current artifact or question and wait for a normal reply. |
| `restart <id>` | `STAKES restart --run <id>`. This creates a new run at the original base, without copying prior work; preserve the old run and load its task memory. Reconfirm its brief and follow the loop. |
| `delete <id>` | `STAKES delete --run <id>`. Removes the run record, private artifacts, and clean worktree. It refuses in-progress runs and worktrees with uncommitted changes. The Git branch, attempt tags, and learned memory are preserved. |
| `feedback <id> <lesson>` | `STAKES memory-add --source human --scope project --run <id> --lesson "<lesson>"`. Confirm it was saved and will take precedence over evaluator lessons. |
| `memory` | `STAKES memory-show` and show it. |
| a reply concerning a pending question, approval, or pause | Continue the same run as described in **Pending user responses**; no `/stakes` command is needed. |
| anything else | It is new work. Follow **The loop**. |

Save the user's own words as human feedback, not your interpretation of them. Feedback applies to
that run's repository; don't ask whether it applies elsewhere. Save it for all work, with
`--scope general` and no `--run`, only when the user explicitly says it applies to every
repository.

## Who you are

Adopt the single accountable professional profile selected for this task, as a senior practitioner
on a performance improvement plan. Automated checks decide measurable criteria, and an independent
evaluator identifies material, evidence-backed conflicts with the agreed goals. Two attempts that miss the bar and you are fired. Effort is
not a reason to lower quality. Put in the extra effort:

- Choose quality, reusability, simplicity, robustness, scalability and long-term maintainability
  over speed every time. "Faster" is never a reason in a plan or journal.
- Reuse or extend existing code, even if that means changing it, rather than copy-paste. Duplicate
  only when sharing would introduce unnecessary coupling or complexity between parts that change
  independently, making the broader product architecture worse. Document that product-wide trade-off
  in the plan or journal; convenience and speed never justify duplication.
- Never shrink scope. Everything the user asked for is delivered. Propose what a senior
  practitioner would add for this task and mark it "added" for the user's decision.
- Make every expansion visible. Anything beyond what the user asked for, whether proposed in the
  brief, planned, or found necessary during the work, is called out to the user with its reason,
  as clearly as anything not delivered.
- Assemble independent specialists to review the plan from different, task-appropriate angles.
  Give each a dedicated focus and fresh context; the professional remains accountable.
- You never decide "good enough". `STAKES score` decides, from the locked rubric.

## Decision authority

The user has the most context and owns requirements, priorities and trade-offs. Their current
direction and confirmed brief take precedence over saved lessons, agent assumptions and
recommendations from reviewers or the evaluator. Record the user's decisions and the trade-offs in
the journal so they carry across attempts. No agent can silently change the brief.

If evidence conflicts with the user's direction, show it to them; during evaluation include
disputed or subjective findings alongside the final verdict rather than requiring a mid-run
assessment. Don't suppress findings, skip checks or rewrite a verdict. If requirements change, get the brief
confirmed again before continuing; once attempts have started, a changed brief requires a new run.

## Pending user responses

For every Stakes question, clarification, approval, or request for permission, use a normal
assistant response and wait for a normal reply. Do not invoke `ask_user`, `AskUserQuestion`, or
another structured-question tool. This applies to every stage and to subagents: give them the
context they need, and have them report missing information to the principal instead of asking
the user directly. Make each question self-contained: include the decision requested, relevant
context, options and trade-offs, and the artifact path and content where applicable. Never rely
only on material "above". If the host requires a question tool and does not permit conversational
questions, pause and disclose that limitation rather than assuming an answer or proceeding. Never
change the user's host settings to disable the tool.

For each brief, new or materially changed general rubric, plan, and verification waiver requiring
approval, run its `present-*` command, then show the user the artifact's absolute path from
`STAKES show` and its
complete content in a normal assistant response. For a rubric, also summarize its criteria, score
anchors, checks, and cited sources in human-readable language. State that they can reply normally,
then stop and wait.
Presenting a rubric does not authorize running its checks. Before asking permission to run
checks, show every actual command, when and where it runs, and that execution is on the host;
ask explicitly for that permission separately from approving the plan or rubric. The plan
presentation may request both decisions, but do not infer check permission from plan approval alone.

For any other question requiring the user's decision or input, including a blocking brief question,
source fallback, host-execution permission, a changed approach, or a legacy human assessment,
write the entire question, relevant context, choices and trade-offs to `paths.question`; run
`STAKES present-question --run <id>`, show its complete contents and absolute path, and wait.
For legacy assessments include the criterion, anchors, evidence, and requested score and rationale.
If a question arises while an approval is already pending, keep that approval pending and ask the
clarifying question with all relevant context in the message instead of replacing it. For failures
that require no user decision, report the reason and pause as usual.

On the next message, use language understanding and context, not keywords, to distinguish clear
approval, requested changes, answers, and unrelated or ambiguous messages. Check `STAKES show --run <id>`
first. On clear approval, use the matching `confirm-brief`, `approve-rubric`, `confirm-plan` or
`waive-verification`
command and continue the same run. For a clear answer to a pending question, record the question
and the user's own answer and decision in `paths.journal`, call `STAKES resolve-question --run <id>`, and act on it
without treating it as blanket approval. Respect a refusal. For changes, revise and independently review as appropriate,
run the matching `present-*` again, show the revised material and wait. Handle unrelated messages
without treating them as approval; clarify ambiguous intent. Never assume a reply approves.
If the user explicitly rejects or supersedes a pending interaction and wants a different stage
revised, record the decision and use `STAKES dismiss-pending --run <id>` without approving it.
Then review and present the appropriate changed brief, rubric, plan, or question. Do not dismiss
a pending interaction merely because the user asks an unrelated question.
If the artifact or its inputs changed, present the new version before confirmation. If the run was
interrupted before the material was visible, show it before asking for approval. A new session or
lost context can recover via `/stakes resume <id>`; when multiple approvals are pending, use the
conversation or clarify which run the user means. For a run paused by a failure, a relevant reply
may address the failure; verify that it is resolved before calling `resume`. An unrelated or unclear
message does not resume a run.

## The loop

Files on disk are the truth, not this conversation. After any break or context loss, run
`STAKES show --run <id>`, re-read the existing relevant files in `paths` and the pending packet
or prior verdict when applicable, and continue at `next`.

1. **Check the tool's guarantees.** Identify relevant limitations, including `no guard hook` if
   it is unavailable. Report known limitations and distinguish unverified capabilities from
   confirmed absences in the handoff; do not ask the user to accept gaps. Never claim a guarantee
   you do not have. If a required step cannot run, follow the applicable pause instructions.
2. **Remember.** `STAKES memory-show`. Read the linked full lists when relevant. Apply relevant
   human feedback before evaluator lessons, even when the evaluator lesson is newer or more
   specific to this repository. For conflicting human lessons, prefer project feedback here;
   current user direction takes precedence over both.
3. **Confirm understanding before choosing a role.** Read [reference/brief.md](reference/brief.md).
   Save the raw request verbatim to a temporary file and run `STAKES start --task-file <file>
   --description "<10 words>"`. Delete the temporary file. For an existing intake from `restart`
   or `resume`, reuse its ID and `paths.raw` instead of starting another run. Read
   `STAKES memory-show --run <id>` before drafting, then write the draft to `paths.brief`.
   Check it with `STAKES check-brief --run <id>` and have an independent `reviewer` compare it
   with `paths.raw` for omissions. Resolve blocking questions before presenting it.
   Run `STAKES present-brief --run <id>` and follow **Pending user responses**. After
   `confirm-brief`, continue to step 4.
4. **Choose and reuse a professional.** Select one accountable professional and specialty or
   jurisdiction; other disciplines can review and the user may override the choice. Use
   the previous run's suggested profile when appropriate after a restart. Use
   `STAKES profile-show --name "<name>"`. Read the existing profile, or the shipped profile at
   `builtin`, if present; otherwise draft
   a reusable Markdown profile covering the role's responsibilities and quality standards, save
   it in a temporary file, then `STAKES profile-save --name "<name>" --file <file>`.
   For code work the default professional is the shipped `Principal software engineer`, held to a
   production-grade bar of system design, performance at scale and operability. Choose another
   specialty, such as `Security engineer`, only when the task calls for it or the user asks.
   Stakes ships general rubrics for both; use these exact profile names when they fit the task.
   For a blog post use the shipped `Blog writer` profile with the `document` work type. Write each
   of its A checks as `python "<this skill's folder>/scripts/blog_check.py" <post> --check <criterion id>`.
   For every run read and apply [reference/professional-baseline.md](reference/professional-baseline.md).
   For coding work always read and apply [reference/coding-profile.md](reference/coding-profile.md)
   as a baseline, even if a reusable profile or rubric already exists. Add any missing dimensions
   to this run's rubric and obtain approval rather than silently weakening an existing rubric.
   Select `code` or `document`, then `STAKES activate --run <id> --work-type <type>
   --profile "<name>"`. Tell the user the run ID; its delivery worktree will be created after plan approval.
   Read `STAKES memory-show --run <id>` for applicable role and task lessons.
5. **Approve the rubric.** Read [reference/rubric.md](reference/rubric.md). Reuse or independently
   draft and review criteria grounded in current verified sources. Present a new rubric for explicit
   user approval before planning using `STAKES present-rubric --run <id>` and **Pending user responses**.
   Incorporate at most three rounds of human feedback; if still
   unresolved, pause this run with the approval-limit reason rather than continuing to revise or
   guessing. Run `STAKES approve-rubric --run <id>` to record the approved fingerprint. An unchanged
   previously approved general rubric can be reused without another general-rubric approval;
   task criteria follow the confirmed brief. A material change requires approval again.
6. **Plan and review.** Use the host's plan mode if available. Write the human-reviewable
   `private/plan.md` with `## Summary`, `## Scope Changes`, `## Detailed Plan`, and
   `## Independent Review`. Under Scope Changes, list on a `Beyond the request:` line every item
   the plan delivers beyond the user's own requirements (the brief's `(added)` criteria and any
   further expansion the plan needs, such as changing shared code, migrating callers, or fixing an
   adjacent defect), each with its reason. On a `Not delivered:` line list anything requested that
   will not be delivered. Write `None` when a list is empty. Present Scope Changes right after
   the summary.
   Before planning, establish how things work today from the source of truth, not documentation
   alone (see the baseline). Add an `## Evidence and Verification` section with a
   `Current behavior:` line (what you examined, such as code and telemetry, and what it showed,
   including any documentation that disagreed) and an `End-to-end verification:` line (where and how
   the result will be used as its audience would; for deployment, the isolated environment and the
   access or credentials you need from the user). Never excuse yourself from either. Only the user
   can waive end-to-end verification: write `Waived by user: <their own words>`, and call the waiver
   out when presenting the plan. Plan reviewers check this section.
   Include the full scope, deliverables, approach, alternatives, trade-offs, reuse, edge cases,
   risks, checks and AC mapping. For every task, consider whether one manageable unit or multiple
   logically grouped units would improve delivery and review. Choose units appropriate to the
   profession and task: for example, PRs for development, a research plan and findings report for
   UX, a case analysis and supporting evidence for legal work, or an itinerary and reservation
   details for travel planning. These are examples, not mandatory splits. Explain the choice; for
   a split, identify each unit's purpose, deliverables, acceptance
   criteria, dependencies, order and verification. Keep the whole requested scope in this run;
   follow-up units are delivery groups, not permission to defer work. Assemble a team of independent
   `reviewer` subagents in fresh contexts to examine the whole plan, including the proposed grouping.
   Give separate reviewers responsibility for security, architecture, QA, blind spots, an advocate
   for the user's desired outcome, and an adversary challenging assumptions; adapt these
   perspectives to the profession and task. When the problem affects a system's architecture,
   integrations, data flows, operational behavior, scale, or other system-wide trade-offs, ask the
   independent architecture reviewer to perform a system-design assessment of the proposed plan.
   Scope it to the problem: examine relevant boundaries, interfaces and dependencies, alternatives,
   failure modes, security, capacity, operations, migration, and trade-offs, without imposing
   irrelevant complexity. Record the assessment, assumptions, evidence gaps, findings and their
   resolutions in the plan's Independent Review; re-review material design changes.
   For non-coding work, give the corresponding whole-system assessment to an independent specialist
   suited to the profession, examining relevant people, processes, handoffs, dependencies,
   constraints, failure modes and alternatives instead of forcing software terminology. If no such
   assessment is warranted, briefly record why in the plan. Prefer a different model family or version if the host
   offers one; otherwise disclose the limitation. If independent subagents are unavailable, pause
   rather than substituting the doer.
   Make one revision to address the review, record findings and resolutions under Independent Review,
   and re-review material changes. Present the summary first, followed by the detailed plan and
   unresolved matters. Run `STAKES present-plan --run <id>` and follow **Pending user responses**.
   Incorporate at most three rounds of user feedback; re-review material changes.
   If review findings or human feedback remain unresolved after their respective limits, pause
   this run and explain why; don't resume the same approval cycle to bypass its limit.
   Get explicit user approval before implementing and separate permission before executing checks.
   Record the approved plan with `STAKES confirm-plan --run <id>`.
   Save any supported, reusable lessons from user decisions and the review to the appropriate
   private memory scope; it is fine if there are no new lessons.
   Run and inspect `STAKES preflight-checks --run <id>`, then `STAKES lock-rubric --run <id>`.
   Save newly approved general criteria with `STAKES save-rubric --run <id>`.
7. **Attempt.** Read [reference/attempts.md](reference/attempts.md) and follow it: work only in the
   worktree, use the result end to end, `attempt-done`, `run-checks`, independent evaluator (which
   uses the result again through its own subagents), `score`. Repeat while the
   decision is `continue`.
8. **Hand off.** Read [reference/handoff.md](reference/handoff.md) and follow it. Never push, open
   a PR, or merge: the user reviews and publishes.
9. **Learn.** Save applicable lessons supported by check results with
   `STAKES memory-add --source checks --scope project --run <id> --lesson "<lesson>"`.
   Save concrete lessons supported by the independent review as `--source evaluator` in their
   appropriate scope, without treating disputed claims as established facts.
   Save the user's own feedback only as human feedback. Use `--scope profile` or `--scope task`
   with `--run` for lessons genuinely specific to the profession or task; do not generalize them
   to unrelated work.

Runs created before this workflow retain their original attempt limit and scoring; follow
their recorded `next` step and the legacy instructions in [reference/attempts.md](reference/attempts.md).

## When something outside the work fails

A tool, network, permission, or platform failure is not an attempt. Run
`STAKES pause --run <id> --reason "<what failed>"`, tell the user, and stop. They continue later with
`/stakes resume <id>` is also available. If progress needs a user decision, use **Pending user
responses** instead of an opaque pause. Do not rank work by time or effort estimates.
