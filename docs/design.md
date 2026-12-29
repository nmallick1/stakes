# stakes design

## Current workflow (v0.10)

**Router and fresh subagents.** The main session only routes: it starts each role as a fresh
subagent, relays between them and the user, runs the Stakes CLI and reports. Roles see the files
and the user's request, not the earlier conversation, so the work stays grounded and the people who
write, do and judge it stay apart. The roles are the `rubric-author` (brief and full rubric with
checks), the `doer` (one accountable professional, always on a performance improvement plan),
`reviewer`s and the `evaluator`. The doer runs on the session's model; independent roles prefer a
different model family, chosen by the router from what the launch tool offers. If the host hides
the current model, the router tries to inherit it and discloses a concrete fallback if inheritance
cannot launch the doer. Finished subagents are continued by message where the host supports it;
otherwise a fresh one resumes from the files.

**At most two approvals.** The user replies in the chat; there is no approve command.

1. The rubric (`present-rubric`), which shows how the work will be measured. The brief remains an
   internal contract and is never shown; task criteria carry its acceptance criteria, while the plan
   carries decisions and defaults. When the general criteria match ones the user approved before,
   `present-rubric` records the approval itself and the rubric is shown with the plan.
2. The plan (`present-plan`). The doer looks ahead so the user needn't come back: risks and
   changes ahead, a table of decisions made for the user with informed defaults, and the commands
   it will run. Independent reviewers check it, and the doer keeps revising until no material
   finding remains, so the user adds what only they know rather than finding holes. Approval also
   covers running further commands within the work's scope.

The approval fingerprint covers the brief and the criteria but not check commands, so the rubric
author can fix a check that fails its preflight rehearsal without asking again; the lock
fingerprint covers everything. A question or a verification waiver pauses the run only when
something truly needs the user.

Approval of the rubric doesn't freeze it on its own. If the user asks for something a criterion
blocks (a report that must link local images when a check allows changes to one file only), the
router tells them which criterion blocks it, why, and the smallest revision; the rubric author
makes it, the doer updates the plan, and `present-rubric --with-plan` records both as shown so one
reply approves both. Plan approval is the cutoff: after `confirm-plan` the scripts refuse to
present or approve the rubric or plan again, so nobody can loosen the criteria once work starts.
Check commands and timeouts are the one exception: they stay editable until `lock-rubric` so that
preflight can fix a broken one, and the router has only broken ones fixed. A criterion that blocks
legitimate work during implementation is reported to the user, who either continues within it or
pauses the run and starts another cycle with `/stakes restart`.

**Attempts.** After plan approval the router rehearses the checks, locks the rubric (creating the
worktree) and tells the doer to implement. Each attempt is snapshotted, checked, reviewed by coding
specialists where relevant and judged by the evaluator, which also uses the result end to end
through its own subagents. A run has an initial attempt and one correction. An attempt counts only
when `attempt-done` snapshots it, and that refuses work with files changed after the doer's
verification record, so a turn cut short (for example by the machine sleeping) is continued, not
scored. A check the machine slept through is detected by a ticking thread and run again.

**Gaming.** Confirmed gaming fails the attempt. The guard uses an allowlist: only the main session
(the router), the rubric author and the evaluator may see how work is scored. The evaluator keeps
its other limits: its packet, the worktree and its own run's scoring only, verdict-only writes and
no shell. Every other subagent (the doer, the reviewers, and any ordinary helper the doer or
evaluator starts) is kept from reading the scoring code, calibration data, per-run check files,
hooks and the evaluator's instructions. It can write only the run's worktree and its private and
handoff folders, may run only read-only Stakes commands (memory is saved by the router) and may
start only Stakes reviewers and ordinary subagents. Both hosts add an agent ID (and Copilot a
parent ID) only to a subagent's tool calls, which is how the guard tells the main session apart;
the role comes from the agent type. New checks and calibration
live in `runs/<id>/checks/`, outside the worktree and `private/`, and their content is included in
the rubric lock fingerprint. Checks that use those files run only at scoring. `attempt-done` lists
tampering in the packet (deleted or skipped tests, removed assertions, suppressions, changed test,
lint, coverage or CI settings) and, for the correction, what changed since the first attempt with
its check results.
The evaluator rules on each item, looks for metric gains that don't improve the work and for text
addressed to the grader, and writes its own end-to-end scenarios. Scoring refuses a verdict that
skips an item, and any confirmed gaming blocks retention.

The script verifies structure and fingerprints, not the truth of a reviewer's claims, and code
cannot verify that a person saw an approval. The guard is text matching, not a sandbox. Earlier
workflows are not supported.

## Host notes

These were verified in Copilot CLI; Claude Code uses the same plugin format.

- `disable-model-invocation: true` hides a plugin skill entirely, including from `/stakes`, so the
  skill omits it and its description limits it to explicit `/stakes` use.
- Copilot runs Claude-format plugin hooks with Claude-shaped payloads (`session_id`, `tool_name`
  of `Bash` even for PowerShell, `tool_input`), honours the `windows` command override and shows
  the deny reason to the model.
- Subagent tool calls carry the agent type (for example `stakes:evaluator`), their own
  `session_id` and the parent's `parent_agent_id`. Whenever a session runs `stakes_run.py ... --run
  <id>`, the guard records that session on the run, which binds its subagents to the run too.
- PowerShell's `[Text.Encoding]::UTF8` adds a BOM to piped stdin, so the hook wrapper uses a
  BOM-less encoding and `guard.py` reads `utf-8-sig`.
- Evidence is bound to the snapshot: the packet's `meta.json` records the attempt commit, and checks
  and scoring refuse a worktree that differs from it.
- Locks are OS file locks released when a process dies. Check timeouts kill the whole process tree
  (a Windows job object or a POSIX process group).