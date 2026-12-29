# Step: attempts and evaluation

A run has at most two attempts: the implementation and one correction. The approved rubric and plan,
and the brief behind them, are fixed.

## The doer

1. Work only in the run's worktree and complete the whole approved scope.
   - Implement in the planned units, with clear file or section boundaries and logically grouped
     local commits where practical. Track each unit's deliverables, commit ranges and any
     correction commits.
   - The plan approval covers running commands within the scope of this work; don't stop to ask.
     Never push, merge or open a pull request.
   - Run the rubric's checks yourself in the worktree as often as helps; they are how the work will
     be measured. Checks that use `STAKES_CHECKS` run only at scoring; skip them.
   - Verify the work, then use it end to end as the plan's `End-to-end verification:` line says:
     for code, run or deploy it and use the feature as an end user, beyond the project's tests. You
     may give parts of this to an ordinary fresh-context helper subagent. Follow the deployment and
     security rules in [coding-profile.md](coding-profile.md).
   - If the work needs a change outside the approved plan, make it only when the agreed scope
     requires it, and record it with its reason in the journal for the handoff, so no expansion is
     silent. If it changes the approach materially, stop and write a question to `paths.question`
     instead. If a criterion or check blocks something the work legitimately needs, stop and write
     a question there naming the criterion, what it blocks, why, and the smallest revision that
     would allow it; don't work around it. The rubric and plan are fixed now, so the user decides
     whether to continue within them or start another run. Start a reply that asks a question with
     "Question written."
2. Write your record of where it ran, the steps you took, what happened, the resources you created,
   and the reason, with evidence, for any test, setting or suppression you changed, to
   `private/verification.md` in the run folder, and reply to the router. If the user waived
   end-to-end verification, record what you did and which checks you ran instead. Write it last:
   Stakes refuses an attempt with files changed after the record, as unfinished. Start your reply
   with "Attempt complete."
3. On a correction, fix the causes of the failed checks and blocking findings without changing the
   approved approach, rewrite the record last and reply again, starting "Attempt complete."

Note each finished unit in the journal as you go, so a fresh doer can pick up after an
interruption.

## The router

An attempt is counted when `attempt-done` snapshots it, so snapshot only finished work. Treat the
doer's reply as done only when it starts "Attempt complete." A reply starting "Question written."
goes to the question steps below. Anything else (an error, an empty or cut-off reply, for example
after the machine slept or hibernated) is an interruption, not an attempt; so is an `attempt-done`
refusal for an unfinished record. Message the doer to continue, or, if it is gone, start a fresh
doer with the instructions you gave the first plus "Continue implementing the approved plan in
`<worktree>`; your commits and journal hold your progress." For a correction, add the findings you
gave it and "This is your last attempt." If the next try is interrupted or refused again, pause
with the reason. Reviewers and the evaluator likewise: a cut-off, empty or failed reply is not a
report. Start a fresh one with the same instructions; a fresh evaluator overwrites any
`verdict.json` the cut-off one left (never edit it yourself), and a verdict counts only once an
evaluator replies with its path. Pause after a second failure in a row.

For each attempt the doer reports done:

1. `STAKES attempt-done --run <id> --verification <run folder>/private/verification.md`. It commits
   and tags the attempt and builds the evaluator's packet, including `tampering.json`.
2. `STAKES run-checks --run <id>`. Checks run on the snapshot; the worktree is reset after each. A
   check the machine slept through runs again on its own; if `slept` still lists one, run
   `run-checks` again before going on. If it still does, pause: "the machine keeps sleeping during
   checks; keep it awake, then `/stakes resume <id>`".
3. For coding work, start independent fresh-context `reviewer` subagents for quality, simplicity,
   robustness, scalability and long-term maintainability, one per perspective, on models chosen as
   the skill's **Models for subagents** says. Give each the packet and worktree paths, not the plan
   or journal. Put their complete verbatim reports in a temporary JSON file with exactly the keys
   `quality`, `simplicity`, `robustness`, `scalability`, `maintainability`, run
   `STAKES attach-reviews --run <id> --file <file>` and delete the file.
4. Whatever the checks showed (once none is listed as `slept`), start a fresh-context `evaluator`
   with only "Evaluate the stakes packet at `<packet path>`. The doer ran on `<doer model>`. Start
   your subagents on `<evaluator model>`." on the model you chose for it. It writes the packet's
   `verdict.json`; never write or alter it. Unless the user waived end-to-end verification, the
   evaluator uses the result through its own subagents, in the worktree without changing it and
   only in the environment the user approved. If verification is `blocked`, don't score. Retry a
   fixable launch or command error once within the approved plan; if it is still blocked, or new
   access or a decision outside that plan is needed, pause with what is needed. After the user
   resolves it, run the evaluator again.
5. `STAKES score --run <id>`. An attempt is retained only when every check passes, the quality
   score clears its bar, end-to-end verification passed (unless waived), no material concrete
   finding blocks, and the evaluator confirmed no gaming. Subjective, disputed and minor findings
   don't block but go to the user with the verdict.
6. On `continue`, give the doer the failed checks and the blocking findings and gaming with their
   evidence, then repeat these steps once. On `retained` or `fired`, hand off. A fired run hands
   back its best attempt.

Only the user can waive end-to-end verification. If they ask to skip it, run
`STAKES present-waiver --run <id> --user-words "<their own words>"`, show the waiver and wait for
their reply; record it with `STAKES waive-verification --run <id>` only after they confirm. Never
waive it on anyone's behalf, and never waive a failure the evaluator observed: that is fixed in the
next attempt.

If the doer reports a criterion blocking legitimate work, run `STAKES present-question --run <id>`
and show the question: which criterion, what it blocks, why, and the smallest revision that would
allow it. The rubric and plan can't change in this run, so nobody loosens the bar mid-run. Offer
two choices:

- **Continue within the current rubric:** record the user's words in the journal, run
  `STAKES resolve-question --run <id>` and relay the answer to the doer.
- **Start another cycle:** run `STAKES pause --run <id> --reason "<criterion> blocks <what>"`, then
  follow `restart <id>` in the skill's route table; the old run is marked superseded. Give the new
  rubric author the user's own words about the change and the old criterion ID.

Tool, network and platform failures are not attempts. Pause with the reason when the same failure
repeats or needs the user, and resume after it is resolved.
