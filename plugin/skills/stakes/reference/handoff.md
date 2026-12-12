# Step: hand off to the user

The user reviews and publishes. stakes never pushes, opens a PR, or merges. The guard hook blocks
those during an active run, and you must not try to get around it.

Write these files in `paths.handoff`:

- `summary.md`: outcome (`retained` or `fired`), the attempt handed off, automated check results,
  human assessments and evidence, and any remaining failures or unassessed criteria. Say what the
  checks cannot establish; do not present them as a guarantee of overall quality. If fired, say so
  plainly at the top. For legacy runs, report code and judged scores separately.
- `pr-description.md`: a ready-to-paste pull request description. Include what changed and why; how
  each acceptance criterion is met and verified (AC-n → test or section); risks and rollback; and
  anything the reviewer should look at closely.
- `review-guide.md`: the order to read the change in, the decisions and trade-offs (from the
  journal, minus private reasoning), and how to run the checks.

If the work splits naturally into separate logical changes, say so in `review-guide.md` and list
the commits for each. Do not create more branches unless the user asks.

Then tell the user, briefly:

1. the outcome, automated results, human assessments and any unmeasured quality;
2. the branch (`stakes/<id>`) and worktree path, and the handoff folder;
3. how to look at it: `git -C <worktree> log --oneline <base>..HEAD` and `git -C <worktree> diff <base>`;
4. that publishing is theirs: push the branch and open the PR when they are happy;
5. that they can add their own feedback with `/stakes feedback <id> <lesson>` (shown with this run's
   actual ID). Their feedback takes precedence over evaluator lessons in future runs, without
   changing this run's verdict;
6. that when they are done, `git worktree remove <worktree>` cleans up the worktree (the branch
   and tags stay).
