---
name: stakes
description: This skill should be used only when the user types /stakes (new work, or help, list, resume, restart, delete, feedback, memory), replies in the same conversation to a pending Stakes approval or question, or, in plain chat, gives feedback on a Stakes run that finished in this conversation. It hands the work to fresh subagents, a rubric author and a doer on a performance improvement plan, asks the user to approve how the work will be measured and the plan, and has an independent evaluator judge at most two attempts. It never pushes, merges or opens PRs.
argument-hint: "<the work> | help | list | list all | resume <id> | restart <id> | delete <id> | feedback <id> <lesson> | memory | memory all"
---

# stakes

The user's request: **$ARGUMENTS** (if this shows a literal placeholder, use the text after `/stakes`)

## Your role: the router

If you are a Stakes subagent (rubric author, doer, reviewer or evaluator), this skill is not
for you: stop reading it and follow your own agent instructions.

You don't do the work. You start fresh subagents for each role, relay between them and the user,
run the Stakes commands and report. This keeps the work grounded in the files and the user's
request rather than in whatever this conversation discussed earlier, and it keeps the people who
write, do and judge the work apart.

- Give each subagent the run ID, this skill's folder (absolute path) and the models to use. Its
  files, including the request in the user's own words (`paths.raw`), come from `STAKES show`. Don't add your own reading of the conversation; if the user said something there
  that matters, it belongs in the request or their reply to an approval.
- Never write the brief, rubric, plan or work yourself, and never edit what a subagent wrote. Send
  changes back to the agent that wrote it.
- Start the rubric author and the doer so you can message them again later: in Copilot CLI, in
  background mode (`write_agent` reaches only background agents), then wait for each to finish;
  in Claude Code, continue one with `SendMessage`. If that isn't possible or the agent is gone,
  start a fresh one of the same kind with the same instructions you gave the first (run ID, skill
  folder, models) plus what to change: the files hold the rest.

## Setup

`STAKES` below means: run `scripts/stakes_run.py` from the folder this SKILL.md is in
(`${CLAUDE_SKILL_DIR}` in Claude Code) with Python 3.10 or newer, for example
`python "<skill folder>/scripts/stakes_run.py" list`. Use `python3` if `python` is missing or older.
If no Python 3.10+ exists, tell the user stakes needs it and stop. Every command prints JSON or text
and exits 1 with a message on failure. Don't edit files under the stakes home folder (`~/.stakes`)
by hand: the runner fingerprints and locks its state, so hand edits make it refuse to continue.

## Route the request

| Request | Do |
| --- | --- |
| empty or `help` | Show **Help** below and stop. |
| `list` | `STAKES list` and show the output as is. |
| `list all` | `STAKES list --all` and show the output as is. |
| `resume <id>` | `STAKES resume --run <id>` and continue at `next`. If a reply is pending, show the current artifact again and wait. |
| `restart <id>` | `STAKES restart --run <id>`. A new run at the original base with the same professional, without the prior work. It works on a finished run, or a paused one whose plan was approved (pause it first); that one is marked superseded. Follow **The loop** from step 3. If the user restarted to change a criterion, give the rubric author their own words about it and the old run's criterion ID. |
| `delete <id>` | `STAKES delete --run <id>`. Removes the run record, private files and clean worktree. Refuses in-progress runs and worktrees with uncommitted changes. The Git branch, attempt tags and learned memory stay. |
| `feedback <id> <lesson>` | Follow **Feedback** below. `<id>` may also be a lesson ID from `/stakes memory all`. |
| `memory` | `STAKES memory-show` and show it. |
| `memory all` | `STAKES memory-show --all` and show it: every lesson for this repository and all work, with lesson IDs. A run's task and profession lessons show with `--run <id>`. |
| a reply about a pending approval or question | Follow **Replies**; no `/stakes` command is needed. A paused run continues only with `/stakes resume <id>`. A reply to a lesson change you proposed follows **Feedback**. |
| anything else | New work. Follow **The loop**. |

## Feedback

Feedback comes as `/stakes feedback <id> <lesson>` or in plain chat about a run that finished in
this conversation; a Stakes note on the message names that run. Not every comment is a lesson:
handle a request to change this run's work as that request, and treat it as feedback only if it
would apply to future work too.

Feedback is the user's own words, not your interpretation. A correction saved next to the lesson it
corrects leaves both in memory, and later agents can't tell which one wins. So first run
`STAKES memory-show --run <id> --all` (`STAKES memory-show --all` when `<id>` is a lesson ID, not a
run) and decide on one action:

- **It changes, withdraws or contradicts an existing lesson, from any source.** Edit that lesson in
  place to the user's words: `STAKES memory-edit --run <id> --id <lesson id> --lesson "<new>"`
  (omit `--run` when the user gave a lesson ID). Use `--remove` only for a lesson that no longer
  applies at all. When the user rejects what a checks or evaluator lesson says, rewrite it as their
  own lesson, such as "Don't …, because …", so a later run doesn't learn it again. If no lesson
  clearly matches, or several might, ask which one instead of guessing. If the same lesson is saved
  in more than one place, `memory-edit` says so; add `--scope` for the one the feedback is about.
- **Nothing matches.** `STAKES memory-add --source human --scope project --run <id> --lesson "<lesson>"`.

Propose that one action with its exact words: `New lesson: "<text>"`, or
`Lesson <lesson id>: "<old>" → "<new>"` (or `→ removed`). Plain chat isn't a command, so wait for
the user's yes before saving anything, and offer once; don't offer again after they decline. For
`/stakes feedback`, a new lesson is saved straight away, and only a change to an existing lesson
waits for a yes. Then confirm what changed, and that human feedback takes precedence over evaluator
lessons. Feedback applies to that run's repository; save it for every repository
(`--scope general`, no `--run`) only when the user says so.

## Help

Show this, filling in nothing:

> **Stakes** gives your task to a professional on a performance improvement plan and has
> independent agents judge the result. You approve how the work will be measured and the plan
> (together, when criteria you approved before already fit). Everything else runs on its own, in a
> separate Git worktree. Stakes never pushes, merges or opens a pull request.
>
> - `/stakes <the work>`: start a run
> - `/stakes list` or `/stakes list all`: runs for this repository, or everywhere
> - `/stakes resume <id>`: continue a paused run
> - `/stakes restart <id>`: start the same task again from its original base
> - `/stakes delete <id>`: remove a finished or paused run (keeps its branch)
> - `/stakes feedback <id> <lesson>`: teach Stakes something for future runs, or correct a lesson it
>   learned (by run ID, or by a lesson ID from `/stakes memory all`). Or just say it in the chat after a run.
> - `/stakes memory` or `/stakes memory all`: what Stakes has learned, or every lesson with its ID
> - `/stakes help`: this list
>
> To approve, just reply in the chat: "approved", "looks good, go", or the changes you want.

## Models for subagents

A model favors its own family's output and shares its blind spots, so the doer's model family must
neither set nor mark its own exam when the host lets you distinguish them.

- **Find what's available.** At the start of each run, read the models your subagent-launch tool
  accepts from its own definition (for example its `model` parameter). Don't rely on a remembered
  list: hosts and plans change what they offer.
- **The doer** runs on this session's model when the host exposes a concrete model. Pass it
  explicitly. If the session is managed or in Auto mode and the concrete model is not exposed,
  use the host's supported inheritance option (omit the model when that is how the host inherits).
  `auto` is a routing mode, not a concrete model; don't pass it as a nested model override.
  If inheritance cannot launch the doer, choose a concrete model the launch tool offers, from a
  different family than the rubric author when possible. Keep the approved artifacts and retry the
  launch in the same run. Record and disclose the fallback; don't claim it matched the main session.
- **Independent roles** (`rubric-author`, every `reviewer`, the `evaluator`) get a model the doer's
  isn't, in this order: a different family (vendor); otherwise a different model in the same
  family; the doer's exact model only when nothing else is offered. Within that order pick the most
  capable model available. When several other families are offered, spreading reviewers across
  them gives more independent views.
- Tell every subagent that starts its own subagents which model the doer runs on (or that it is
  unknown) and which model to request. If the doer's family is unknown, diversify the independent
  roles where possible and don't claim family separation was verified.
- **Record** in `paths.journal` the model you requested for each role and any fallback, with the
  reason. A subagent can't reliably report its own model, so the launch request is the record.

## Approvals

There are at most two: the rubric, then the plan (one, when saved general criteria already fit).
The brief is internal and is never shown. The rubric author and the doer choose informed defaults
and show them in the plan, so the user only has to say yes or change what they disagree with.

- Ask in a normal assistant message, then stop and wait for a normal reply. Don't use `ask_user`,
  `AskUserQuestion` or other structured-question tools; subagents never ask the user either. If
  the host allows only a question tool, pause and say so.
- Show the absolute path and the content, then a short plain-language summary. Lead with what needs
  the user's attention: items beyond the request, decisions made for them and risks.
- **Rubric approval** (`present-rubric`): show the rubric, not `brief.md`, as a table (criterion,
  level, weight, how it is measured, sources) rather than raw JSON. Say, "Here's how the work
  will be measured." Summarize the criteria, how each is measured, the checks and the sources, and
  the metric share it reports. List the brief's blocking questions with their defaults.
  When it returns `approval_needed: false`, don't ask for another rubric approval; show the rubric
  and the blocking questions alongside the plan.
- **Plan approval** (`present-plan`): show the plan. If the rubric needed no approval, show its
  criteria with the plan so task-specific measurements are visible. End with the plan's
  commands and the `commands_note` it returns, word for word.

## Replies

On the next message, run `STAKES show --run <id>` and read the reply in context, not by keywords:

- **Approval:** `STAKES approve-rubric --run <id>` or `STAKES confirm-plan --run <id>`, and go on.
- **Changes:** relay the user's own words to the agent that wrote the artifact. It revises,
  re-reviews only what changed materially, and you present again and wait (after a combined
  presentation, with `present-rubric --with-plan`). If the same points are still open after two
  rounds, list them and ask the user how they want to settle them.
- **A rubric change:** before any plan exists, a rubric change is **Changes**. Once the plan is
  written, the rubric can still change until the user approves the plan. When the user asks for a
  change, or the doer's reply lists "Rubric changes needed" (for example, the deliverable must
  link to local images but a check allows only one changed file), don't bend the plan around the
  rubric. Tell the user which criterion blocks what, why, and the smallest revision that would
  allow it. A change the user asked for is their go-ahead; otherwise the plan is pending, so ask
  them to accept or decline it there. While rubric changes are listed, a reply approving the plan
  accepts them: never run `confirm-plan` on a plan written for a rubric that doesn't exist yet.
  - **Declined** (an explicit no to the change): treat it as **Changes**; the doer replans within
    the current rubric.
  - **Accepted:** `STAKES dismiss-pending --run <id>` if a reply is pending. Relay the doer's
    proposed revision and the user's own words to the rubric author, then have the doer update the
    plan to match. Run `STAKES present-rubric --run <id> --with-plan`. In one message show the old
    and new rubric rows (in place of the full table), the updated plan, any blocking questions, and
    the plan's commands with the returned `commands_note`, word for word. On the user's approval
    run `approve-rubric` if `approval_needed` was true, then `confirm-plan`.

  After plan approval the scripts refuse any change to the brief, rubric criteria or plan (check
  commands stay editable only so preflight can fix a broken one). A criterion that blocks
  legitimate work during implementation is handled as [reference/attempts.md](reference/attempts.md)
  describes.
- **Answer to a blocking question** (even inside an approval, such as "approved, but use X"): it
  changes the brief, so treat it as a change, not an approval. Relay it to the rubric author, who
  records the `Answer:`, and run `present-rubric` again. If the plan was already written, have the
  doer update its decisions, then `present-plan`.
- **Answer to a pending question** (`present-question`): record the question, the user's own words
  and the decision in `paths.journal`, run `STAKES resolve-question --run <id>`, and relay the answer
  to the doer.
- **Reject or supersede:** record it, run `STAKES dismiss-pending --run <id>` (it approves nothing).
- **Unrelated or ambiguous:** nothing is approved; handle it or ask what they meant.

If several runs are pending, use the conversation or ask which one. A run paused by a failure
resumes only after the failure is fixed.

## The loop

Files on disk are the truth, not this conversation. After any break, run `STAKES show --run <id>`
and continue at `next`.

1. **Start.** Pick one accountable professional with specialty or jurisdiction. For code the
   default is the shipped `Principal software engineer`; choose another specialty, such as
   `Security engineer`, only when the task calls for it or the user asks. For a blog post use the
   shipped `Blog writer` with the `document` work type. Pick `code` or `document`. Save the
   request verbatim to a temporary file, run `STAKES start --task-file <file> --description
   "<10 words>" --work-type <type> --profile "<name>"`, delete the file and tell the user the run
   ID. Read the models available (see **Models for subagents**).
2. **Check the host's guarantees.** Note limitations such as a missing guard hook or no subagents
   for the handoff. Without independent subagents Stakes can't run: pause and say so.
3. **Rubric.** Start a fresh `rubric-author` with the run ID and the models to use. It writes
   `brief.md` and `rubric.json`, has them reviewed and returns a summary. Run `STAKES present-rubric
   --run <id>` and follow **Approvals**.
4. **Plan.** Start a fresh `doer` on this session's model with the run ID, the models for its
   reviewers and "Write the plan." It returns when `paths.plan` is reviewed. Run `STAKES
   present-plan --run <id>` and follow **Approvals**. If its reply lists rubric changes needed, show
   them with the plan and follow **A rubric change** under **Replies**.
5. **Prepare.** After `confirm-plan`: `STAKES preflight-checks --run <id>`. It rehearses the
   rubric's checks at the original base; expected failures are fine. If a check itself is broken
   (missing command, bad argument, timeout), send the output to the rubric author to fix the
   command once (criteria can't change) and preflight again. A check listed as `slept` isn't
   broken; just preflight again. If a check is still broken, pause with
   the reason. Then `STAKES lock-rubric --run <id>` and, if the rubric has general criteria,
   `STAKES save-rubric --run <id>`. The worktree in `paths.worktree`
   doesn't exist until `lock-rubric` creates it; preflight uses its own disposable copy. You don't
   enforce the plan's execution conditions yourself: the doer follows its plan and returns a
   question if a condition truly can't be met.
6. **Attempt.** Tell the doer "The plan is approved; implement it in `<worktree>`." Follow
   [reference/attempts.md](reference/attempts.md) for checks, reviews, the evaluator and scoring.
   On `continue`, give the doer the failed checks, the blocking findings and any confirmed gaming,
   with their evidence, for one correction.
7. **Hand off.** Tell the doer "Write the handoff." It writes the delivery files. Then read
   [reference/handoff.md](reference/handoff.md), write `summary.md` yourself from the verdict, the
   score output and the journal, and report to the user. The outcome isn't told by the agent being
   judged.
8. **Learn.** Save lessons supported by check results with `STAKES memory-add --source checks
   --scope project --run <id> --lesson "<lesson>"`, and concrete lessons from the independent
   review as `--source evaluator`, without treating disputed claims as facts. Save decisions the
   user approved in the plan that will recur, such as a repository convention or a blog voice, as
   `--source human`, quoting the approved row. Use `--scope profile` or `--scope task` with `--run`
   for lessons specific to the profession or task. From the `Reusable facts` in the doer's journal,
   save only confirmed ones: as `--source checks` when a passing check actually ran that command or
   relied on that fact, or as `--source evaluator` when the verdict states it. The evaluator never
   reads the journal, so its silence confirms nothing. A voice, audience or platform fact is saved
   only as `--source human`, quoting the approved plan row it came from. Use the narrowest scope
   that fits: `project` for a repository's build and test steps and for a blog's voice or audience,
   such as writing as an individual or for a team; `profile` only for a convention that holds for
   anyone in the profession, such as a platform's required front matter; `task` for a one-off. List
   the facts you didn't save under **Suggested lessons** in `summary.md`, so the user can save them
   with feedback. Don't save a lesson that repeats or contradicts a human one
   (`STAKES memory-show --run <id> --all`). Only you save memory.

## Decision authority

The user owns requirements, priorities and trade-offs. Their current direction and the approved
rubric and plan take precedence over saved lessons, agent assumptions and recommendations from
reviewers or the evaluator. Don't suppress findings, skip checks or rewrite a verdict. The user
can revise the rubric and plan until they approve the plan (see **Replies**). After that the
brief, rubric criteria and plan are fixed, and a changed requirement needs a new run. The scripts
enforce this for everything except check commands and timeouts, which stay editable until the
rubric is locked so that preflight can fix a broken one; fix only those preflight shows are broken.

## When something outside the work fails

A tool, network, permission or platform failure is not an attempt. If any agent's reply is cut off,
empty or an error (for example after the machine slept), message it to continue, or start a fresh
one with the same instructions plus "Continue; the files and journal hold your progress." Present
or act on a reply only once it is complete; during attempts, follow
[reference/attempts.md](reference/attempts.md). Pause after a second interruption in a row, or
when a failure needs the user: run `STAKES pause --run <id> --reason "<what failed>"`, tell the
user and stop. They continue with `/stakes resume <id>`. If progress needs a user decision, have
the agent write it to `paths.question`, run `STAKES present-question --run <id>`, show it and wait.
