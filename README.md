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

For code, Stakes works as a **Principal software engineer** by default: system design, performance
at scale and production-ready code. Ready-to-use rubrics cover that profile and **Security engineer**.
Approve one once; later runs reuse it.

Before planning, Stakes looks at how things work today—the code and the app's telemetry, not just
the docs. After the work, it uses the result the way a user would, and an independent verifier tries
it again in an isolated environment. Only you can tell it to skip that.

Other integrations are in future scope.

## Safety and limits

- Checks run on your machine after you approve them; Stakes isn't a sandbox.
- Deployments for testing go only to an isolated environment you approve, never production, with no
  anonymous or public access.
- A guard hook helps stop publishing commands during a run. It's a guardrail, not a security
  boundary.
- Run state and memory stay on your machine, under `~/.stakes`.
- Checks only prove what they test. Reviewer ratings are advisory.

The `stakes/` Python package is the original prototype; you don't need it to use the plugin. See
[docs/prototype.md](docs/prototype.md).

## License

[MIT](LICENSE)
