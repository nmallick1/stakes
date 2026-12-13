# Step: attempts and evaluation

New runs have at most two attempts: implementation and one correction. The approved plan and
rubric are fixed. Implement only after user approval, in the run's worktree, and preserve the
entire agreed scope. If fixing a finding requires a different approach, stop and ask the user;
start a new run for an approved changed plan rather than silently changing the contract.

1. Follow the approved plan. Organize deliverables into the planned work units, with clear file or
   section boundaries and logically grouped local commits where practical. Track the deliverables,
   commit ranges and any correction commits needed for each unit. The units may share the run's
   branch. Complete the whole scope before the run is scored. Verify the work and snapshot it with
   `STAKES attempt-done --run <id>`.
2. With the user's approval to run project code on the host, run `STAKES run-checks --run <id>`.
   Checks operate on the snapshot and reset the worktree after each check.
3. If automated checks fail, run `STAKES score --run <id>` and use the failing checks to guide
   the one correction. Otherwise, for each level H criterion, show the user its anchors and the
   relevant evidence. Ask the user for their own score from 0 to 7 and a reason or evidence.
   Record exactly their assessment with `STAKES assess --run <id> --criterion <criterion-id>
   --score <0-7> --evidence "<user's reason>"`. Never invent, infer, or supply an assessment on
   the user's behalf. If they cannot assess it, pause; it cannot be treated as a pass.
4. Run `STAKES score --run <id>`. A result is retained only if every automated check passes and
   every human assessment is at least 6. Otherwise the first attempt continues and the second is
   fired. Scores and evidence are recorded per attempt; report what was measured and what was not.
5. On `continue`, fix the defects identified by checks or human assessments without changing the
   approved approach. Repeat snapshot, checks, assessment and scoring once. On `retained` or
   `fired`, follow [handoff.md](handoff.md). A fired run hands back its best attempt.

Tool, network and platform failures are not attempts. Pause with the reason and resume after the
failure is resolved.

## Legacy runs

Runs created before workflow version 2 retain their recorded attempt limit and original rubric.
For each pending attempt run its checks, start the `evaluator` agent with only "Evaluate the stakes
packet at `<packet path>`", then score its verdict. Follow the legacy result's `continue`,
`retained`, or `fired` decision. The evaluator's judged scores and findings remain part of those
existing runs; do not silently convert them to the new scoring rules.
