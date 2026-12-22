# stakes — work that stands up to review

Give Stakes a task—from code changes to feature proposals. It prepares a plan for review, then
checks the result against a rubric you approve.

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
```

Review the brief, rubric and plan before work starts. Stakes works in a separate Git worktree, runs
the checks you approved and gets independent reviews. It can make one correction attempt. You decide
what to do with the result; Stakes won't push, open a PR or merge.

Quality is measured, not just asserted. Pass/fail checks show the work is complete. Metric checks
score how good it is with math anyone can rerun: for code, how much of the change the tests run
and the complexity, duplication and warnings it adds; for blog posts, what percentage of the
writing style is human-typical versus AI-typical. A blog post must score above 50 on Flesch reading
ease to pass, with 60-70 as the target for plain English. An attempt needs a quality score of at
least 5 out of 7 to be kept. Stakes aims for 70% of the quality bar to come from these numbers and
tells you when a rubric falls short. The evaluator watches for gamed numbers, such as deleted tests.

For code, Stakes works as a **Principal software engineer** by default: system design, performance
at scale and production-ready code. Ready-to-use rubrics cover that profile and **Security engineer**.
For blog posts there's a **Blog writer**: one idea per post, a first-person voice, real stories
and screenshots, and a panel of judges who should mostly take it for human writing.
Approve one once; later runs reuse it.

Before planning, Stakes looks at how things work today: the code and the app's telemetry, not just
the docs. After the work, it uses the result the way a user would. Then the evaluator has its own
subagents try it again in an isolated environment. Only you can tell it to skip that.

Other integrations are in future scope.

## Safety and limits

- Checks run on your machine after you approve them; Stakes isn't a sandbox.
- Deployments for testing go only to an isolated environment you approve, never production, with no
  anonymous or public access.
- A guard hook helps stop publishing commands during a run. It's a guardrail, not a security
  boundary.
- Run state and memory stay on your machine, under `~/.stakes`.
- Checks only prove what they test, and metrics only measure what they count. Reviewer ratings are
  advisory. The complexity metric needs `pip install lizard`.
- The evaluator starts its own subagents, so your CLI has to allow nested subagents (in Copilot CLI,
  see `subagents.maxDepth`). If it can't, the run pauses and asks you.

The `stakes/` Python package is the original prototype; you don't need it to use the plugin. See
[docs/prototype.md](docs/prototype.md).

## License

[MIT](LICENSE)
