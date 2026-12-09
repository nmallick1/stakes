# Step: attempts and evaluation

You get at most three attempts. They are cumulative: all of them build on one branch in the
worktree, each continuing from the previous attempt and its verdict. `STAKES score` decides
whether to stop. You never do.

## Each attempt

1. **Work only in the worktree** (`paths.worktree`). Never change the user's original checkout.
   Follow `private/plan.md`; record every decision and its reason in `private/journal.md`.
2. **Review before you submit.** Ask the relevant `reviewer` roles (for example security, QA,
   regression, simplicity, blind spots) to review the change in parallel. Fix what they find, or
   write in the journal why a finding is wrong.
3. **Snapshot.** `STAKES attempt-done --run <id>` commits everything in the worktree, tags it
   `stakes/<id>/attempt-N`, and builds the evaluator's packet. You cannot change an attempt after
   this, and you must not edit the worktree until `score` has run: checks and scoring refuse a
   worktree that differs from the snapshot. Run-checks restores the snapshot after every check, so
   anything a check creates or changes is undone before the next one.
4. **Run the checks.** Show the user the check commands from the rubric and say they run project
   code on this machine, not in a sandbox. With their OK: `STAKES run-checks --run <id>`.
5. **Independent evaluation.** Start the `evaluator` agent with only this message:
   "Evaluate the stakes packet at `<packet path>`." Do not add context, opinions or excuses. In tools
   that let you choose the agent's model, choose one from a **different vendor** than your own; if
   you cannot, record the gap `evaluator same vendor` (see SKILL.md step 1). The evaluator writes
   `verdict.json` in the packet; only it may write that file. The guard ties the evaluator to the one
   run of this session that is waiting for a verdict, so evaluate one run at a time.
6. **Score.** `STAKES score --run <id>`. Show the user the result: code score, judged score,
   decision, and the findings.

## Decisions

| Decision | Meaning | Next |
| --- | --- | --- |
| `retained` | every criterion meets the bar, no gate failed, nothing above nit severity open | hand off |
| `continue` | not yet good enough, attempts remain | next attempt |
| `fired` | an instant gate failed, or the third attempt missed the bar | hand off the best attempt, and say plainly it missed the bar |

Attempts are ranked by: retained first, then reward, then less open serious-finding severity; a tie
goes to the newer attempt. If an attempt ranks below the best so far, `score` resets the branch to
the best attempt's tag. The worse attempt stays tagged for review. Build the next attempt from there.

## Between attempts

Read `verdicts/attempt-N.json`. Fix the cause of every finding, not just the symptom. Re-plan if
the verdict shows the plan was wrong, and get the changed plan re-reviewed as a whole.

## What does not count as an attempt

Tool, network, permission or platform failures. Pause the run with the reason instead (see
SKILL.md). If the evaluator fails to produce a verdict, that is also an infrastructure failure.
Do not score.
