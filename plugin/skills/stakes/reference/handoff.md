# Step: hand off to the user

The user reviews and publishes. stakes never pushes, opens a PR, or merges. When the guard
hook is installed it blocks these during a run; with or without it, don't work around this.

The doer writes the delivery files below in `paths.handoff`; the router writes only `summary.md`,
from the verdict, the score output and the journal, so the outcome isn't told by the agent being
judged.

- `summary.md` (router): outcome (`retained` or `fired`), then a **Scope** section: what was delivered
  beyond the user's request (the brief's `(added)` criteria, the plan's expansions, changes made
  during the work, and expansions the evaluator reported), each with its reason, and anything
  requested that was not delivered. Write `None` for an empty list. Then a **Verification** section:
  where the evaluator's subagents used the result, what they observed and the outcome, the resources
  created and whether they were removed, or the user's own words waiving it, stated plainly. Then
  the attempt handed off, automated check results, the quality score with each metric's measured
  value and score and the rubric's metric share, advisory ratings with reasons, reviewer findings
  and evidence, including disputed or subjective matters, and any remaining failures or unassessed
  criteria. For coding work include the specialist-review reports or their packet location.
  Distinguish the final decision from the best attempt handed off when they differ. Say what the
  checks cannot establish; do not present them as a guarantee of overall quality. If fired, say so
  plainly at the top. Include relevant host limitations and identify unverified capabilities
  without asking the user to accept them. State the model requested for the doer and for each
  independent role, from the journal, and say plainly where an independent role shared the doer's
  family or exact model because nothing else was offered. List each tampering item with the
  evaluator's ruling and reason, and any confirmed gaming, plainly: the user decides what to trust.
  End with **Suggested lessons**: reusable facts from the doer's journal that weren't confirmed and
  so weren't saved, or `None`.
- For a PR delivery (doer), `pr-description.md` for one PR or a separate numbered PR description for
  each. Each is ready to paste and explains its scope and purpose, acceptance criteria and
  verification, risks, rollback, dependencies, and what reviewers should look at closely.
- For other delivery units (doer), prepare a concise, task-appropriate handoff for each unit: its purpose,
  intended audience, deliverables and locations, acceptance criteria, evidence, dependencies,
  verification, and any remaining limitations. Do not force a PR description onto non-PR work.
- `review-guide.md` (doer): the order to read the change in, the decisions and trade-offs (from the
  journal, minus private reasoning), and how to run the checks.

For a split, `review-guide.md` must list the units, their rationale, delivery order, dependencies,
deliverables and locations, relevant commit ranges and correction commits, plus how to inspect
and verify each unit. Point to `summary.md` for the whole-run verdict, and make clear that it
applies to the combined snapshot, not automatically to every individual unit. Verify each
intermediate unit where feasible, and report any unverified unit or dependency rather than claiming
it is independently ready.

Groups may be committed on the same local branch; do not create extra branches merely to group
work. Explain how the user can publish the planned sequence. A PR tracks its head branch: pushing
more commits to an open PR's head updates that PR. Separate concurrent PRs against the same base
need distinct heads; sequential follow-ups can reuse a branch only when the resulting diff contains
the intended follow-up. Account for the project's merge method when describing later diffs.

## The router, after the doer's files and `summary.md`

When the user gives feedback about this result in the conversation, handle it as **Feedback** in
SKILL.md: propose one exact action (a new lesson, or a change to the lesson it corrects) and save or
change nothing until the user agrees, including before a requested restart. Do not reinterpret it as
evaluator fact or change the old verdict. Generalize beyond the repository only when the user
explicitly requests that scope.

Then tell the user, briefly:

1. the outcome, what was delivered beyond the request and anything not delivered, how the result
   was verified end to end (or that the user waived it), automated
   results, reviewer findings (including disputed and subjective ones) and any unmeasured quality;
2. the branch (`stakes/<id>`) and worktree path, and the handoff folder;
3. how to look at it: `git -C <worktree> log --oneline <base>..HEAD` and `git -C <worktree> diff <base>`;
4. that delivery is theirs: review and publish the planned units when they are happy;
5. that they can add their own feedback with `/stakes feedback <id> <lesson>` (shown with this run's
   actual ID), or just say it in this chat and you'll offer to save it, including any
   **Suggested lessons** from the summary. Their feedback takes precedence over evaluator lessons in
   future runs, without changing this run's verdict;
6. `/stakes restart <id>` creates a new run at the old original base, without copying prior work;
   the earlier worktree and verdict remain available, and task feedback is loaded;
7. that when they are done, `git worktree remove <worktree>` cleans up the worktree (the branch
   and tags stay).
