# stakes — work that stands up to review

Give Stakes a task—from code changes to feature proposals. A fresh professional on a performance
improvement plan does the work, and independent agents check it against a rubric you approve.

![How Stakes works](docs/architecture.svg)

## Install

You'll need Python 3.10+, Git, and Copilot CLI or Claude Code. Use Stakes in a Git repository with
at least one commit:

```text
# Copilot CLI
copilot plugin marketplace add nmallick1/stakes
copilot plugin install stakes@stakes

# Claude Code
/plugin marketplace add nmallick1/stakes
/plugin install stakes@stakes
```

## Use

From the repository you want Stakes to work in:

```text
/stakes add retry with backoff to the upload client
/stakes propose an offline mode for the mobile app
/stakes list
/stakes resume <id>
/stakes feedback <id> <lesson>
/stakes help
```

Feedback becomes a lesson for future runs. You can also just say it in the chat after a run, and
Stakes offers to save it. If it corrects a lesson Stakes already learned, Stakes shows you the
change and, once you confirm, edits or removes that lesson instead of adding a conflicting one.

You approve at most twice, by replying in the chat:

1. **The rubric**, which shows how the work will be measured. If you've approved the same general
   standards before, Stakes shows the rubric with the plan instead of asking for a separate approval.
2. **The plan**. It lists the risks ahead, the decisions it made for you and the commands it will
   run, so you can approve in one read. Approving it also lets the work run further commands within
   its scope.

If you ask for something the approved rubric blocks before you approve the plan, Stakes tells you
which criterion is in the way and why, proposes the smallest change to it, and one reply approves
the revised rubric and plan. Once you approve the plan, both are fixed; to change them, start
another cycle with `/stakes restart`.

Your session only routes the work. A rubric author, the doer, its reviewers and the evaluator each
start fresh as subagents, so your earlier conversation doesn't steer them, and the independent
roles use a different model family from the doer's when your CLI offers one. Stakes works in a
separate Git worktree and can make one correction attempt. You decide what to do with the result;
Stakes won't push, open a PR or merge.

Quality is measured, not just asserted. Pass/fail checks show the work is complete. Metric checks
score how good it is with math anyone can rerun: for code, how much of the change the tests run
and the complexity, duplication and warnings it adds; for blog posts, what percentage of the
writing style is human-typical versus AI-typical. A blog post must score above 50 on Flesch reading
ease to pass, with 60-70 as the target for plain English. An attempt needs a quality score of at
least 5 out of 7 to be kept, with no single metric below 2. Stakes aims for 70% of the quality
weight to come from these numbers and tells you when a rubric falls short.

Stakes guards against gaming. Only the router, the rubric author and the evaluator can see how
scores are computed. The doer, reviewers and any helper they start can't, nor see what the
evaluator is told. Stakes lists every deleted or skipped test, removed assertion, suppressed warning
and changed test or lint setting, and the evaluator rules on each one. It also looks for metric
gains that don't improve the work and text aimed at the grader. Confirmed gaming fails the attempt.

For code, Stakes works as a **Principal software engineer** by default: system design, performance
at scale and production-ready code. Ready-to-use rubrics cover that profile and **Security engineer**.
For blog posts there's a **Blog writer**: one idea per post, a first-person voice, real stories
and screenshots, and a panel of judges who should mostly take it for human writing.
Once you approve a rubric's general criteria, later runs of the same kind reuse them.

Before planning, Stakes looks at how things work today: the code and the app's telemetry, not just
the docs. After the work, it uses the result the way a user would. Then the evaluator has its own
subagents try it again, in the environment you approved in the plan. Only you can tell it to skip
that.

Other integrations are in future scope.

## Safety and limits

- Checks and the commands in the plan run on your machine after you approve the plan; Stakes isn't
  a sandbox.
- Deployments for testing go only to an isolated environment you approve, never production, with no
  anonymous or public access.
- A guard hook helps stop publishing during a run and keeps the doer away from scoring code. It's a
  guardrail, not a security boundary.
- Run state and memory stay on your machine, under `~/.stakes`.
- Checks only prove what they test, and metrics only measure what they count. Reviewer ratings are
  advisory. The complexity metric needs `pip install lizard`.
- The doer, rubric author and evaluator start their own subagents, so your CLI has to allow nested
  subagents (in Copilot CLI, see `subagents.maxDepth`). If it can't, the run pauses and asks you.

## License

[MIT](LICENSE)
