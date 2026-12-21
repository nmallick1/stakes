# Step: attempts and evaluation

New runs have at most two attempts: implementation and one correction. The approved plan and
rubric are fixed. Implement only after user approval, in the run's worktree, and preserve the
entire agreed scope. If fixing a finding requires a different approach, use the skill's
**Pending user responses** instructions to ask the user;
start a new run for an approved changed plan rather than silently changing the contract.

1. Follow the approved plan. Organize deliverables into the planned work units, with clear file or
   section boundaries and logically grouped local commits where practical. Track the deliverables,
   commit ranges and any correction commits needed for each unit. The units may share the run's
   branch. Complete the whole scope before the run is scored. Verify the work, then use it end to
   end as the approved plan's `End-to-end verification:` says: for code, run or deploy it and use
   the feature as an end user, beyond the project's tests. Follow the deployment and security rules
   in the coding profile. Write your record of where it ran, the steps you took, what happened and
   the resources you created, then snapshot it with
   `STAKES attempt-done --run <id> --verification <file>`. Only the user can waive end-to-end
   verification. If they ask to skip it, run
   `STAKES present-waiver --run <id> --user-words "<their own words>"`, show them the waiver and wait
   for their reply under **Pending user responses**; record it with
   `STAKES waive-verification --run <id>` only after they confirm. Never waive it yourself, and never
   waive a failure the verifier observed: fix it in the next attempt.
   If the work turns out to need a change outside the approved plan, ask the user first when it is
   material. Otherwise make it only when it is necessary for the agreed scope, and record it with its
   reason for the handoff. Never expand scope silently.
2. With the user's approval to run project code on the host, run `STAKES run-checks --run <id>`.
   Checks operate on the snapshot and reset the worktree after each check.
3. For coding work, launch independent fresh-context `reviewer` subagents to evaluate quality,
   simplicity, robustness, scalability and long-term maintainability of the submitted snapshot,
   one dedicated reviewer per perspective. Give each the packet and snapshot paths, not private
   planning notes. Collect their complete verbatim reports into a temporary JSON file with exactly
   the keys `quality`, `simplicity`, `robustness`, `scalability`, `maintainability`, each with a
   nonempty string value. Run `STAKES attach-reviews --run <id> --file <file>` and remove the
   temporary file. If independent subagents are unavailable, pause instead of fabricating reports.
   The runner validates report presence, not their independence or truth.
4. Unless the user waived it, start a fresh-context `verifier` agent with only
   "Verify the stakes attempt in packet `<packet path>`". It uses the result independently, in its
   own copy and only in the environment the user approved, and writes the packet's
   `verification.json`; do not write or alter it yourself. If it reports `blocked`, pause and resolve
   what it needs with the user (environment, access or credentials), then run it again, or present
   the user's waiver if they choose to skip it. A failed verification blocks retention.
5. Regardless of check results, start a fresh-context `evaluator` agent with only
   "Evaluate the stakes packet at `<packet path>`". Prefer a different model family or version if
   available; record when it is not. It writes the packet's `verdict.json`; do not write or alter it
   yourself. If review is unavailable or incomplete, pause rather than inventing a verdict.
6. Run `STAKES score --run <id>`. Retention requires all checks to pass, a passed independent
   verification unless the user waived it, and no material concrete
   finding with evidence, a direct link to an agreed criterion, and an explanation of impact.
   Subjective, disputed, minor, or insufficiently supported findings do not block, but are shown
   with the final verdict. H ratings are advisory and do not decide retention. The script validates finding structure and
   applies the rule; it cannot establish that the reviewer's evidence or judgment is true.
   The numeric reward is the normalized automated score (zero when no checks exist) minus the
   sum of blocking finding severities divided by seven. It ranks attempts; it is not an overall
   quality score and does not replace the explicit retention rules.
7. On `continue`, fix the blocking defects identified by checks, the verifier or the evaluator without changing the
   approved approach. Repeat snapshot, checks, independent verification and evaluation, and scoring once. On `retained` or
   `fired`, follow [handoff.md](handoff.md). A fired run hands back its best attempt.

Tool, network and platform failures are not attempts. Pause with the reason and resume after the
failure is resolved.

## Earlier runs

Workflow version 2 retains its original human-assessment workflow: after checks pass, ask the
user to assess each H criterion against its anchors using **Pending user responses**, then record
their own score and evidence using
`STAKES assess --run <id> --criterion <id> --score <0-7> --evidence "<reason>"`. Never invent an
assessment. Score after all assessments or after a check fails. Retention requires every check
to pass and each H score to be at least 6.

Runs created before workflow version 2 retain their recorded attempt limit and original rubric.
For each pending attempt run its checks, start the `evaluator` agent with only "Evaluate the stakes
packet at `<packet path>`", then score its verdict. Follow the legacy result's `continue`,
`retained`, or `fired` decision. The evaluator's judged scores and findings remain part of those
existing runs; do not silently convert them to the new scoring rules.
