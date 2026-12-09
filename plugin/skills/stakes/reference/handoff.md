# Step: hand off to the user

The user reviews and publishes. stakes never pushes, opens a PR, or merges. The guard hook blocks
those during an active run, and you must not try to get around it.

Write these files in `paths.handoff`:

- `summary.md`: outcome (`retained` or `fired`), the attempt handed off, code score and judged
  score, and any findings still open with their severity. If the run was fired, say so plainly at
  the top.
- `pr-description.md`: a ready-to-paste pull request description. Include what changed and why; how
  each acceptance criterion is met and verified (AC-n → test or section); risks and rollback; and
  anything the reviewer should look at closely.
- `review-guide.md`: the order to read the change in, the decisions and trade-offs (from the
  journal, minus private reasoning), and how to run the checks.

If the work splits naturally into separate logical changes, say so in `review-guide.md` and list
the commits for each. Do not create more branches unless the user asks.

Then tell the user, briefly:

1. the outcome and scores;
2. the branch (`stakes/<id>`) and worktree path, and the handoff folder;
3. how to look at it: `git -C <worktree> log --oneline <base>..HEAD` and `git -C <worktree> diff <base>`;
4. that publishing is theirs: push the branch and open the PR when they are happy;
5. that they can record their own review with `/stakes feedback <id> <lesson>`, which ranks above
   evaluator lessons in future runs;
6. that when they are done, `git worktree remove <worktree>` cleans up the worktree (the branch
   and tags stay).
