# stakes design

## Current workflow (v0.9)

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

**Two approvals.** The user replies in the chat; there is no approve command.

1. The rubric (`present-rubric`), which shows how the work will be measured. The brief remains an
   internal contract and is never shown; task criteria carry its acceptance criteria, while the plan
   carries decisions and defaults. When the general criteria match ones the user approved before,
   `present-rubric` records the approval itself and the rubric is shown with the plan.
2. The plan (`present-plan`). The doer looks ahead so the user needn't come back: risks and
   changes ahead, a table of decisions made for the user with informed defaults, and the commands
   it will run. Approval also covers running further commands within the work's scope.

The approval fingerprint covers the brief and the criteria but not check commands, so the rubric
author can fix a check that fails its preflight rehearsal without asking again; the lock
fingerprint covers everything. A question or a verification waiver pauses the run only when
something truly needs the user.

**Attempts.** After plan approval the router rehearses the checks, locks the rubric (creating the
worktree) and tells the doer to implement. Each attempt is snapshotted, checked, reviewed by coding
specialists where relevant and judged by the evaluator, which also uses the result end to end
through its own subagents. A run has an initial attempt and one correction.

**Gaming.** Confirmed gaming fails the attempt. The guard keeps the doer, and the reviewers it
starts, from reading the scoring code, calibration data, per-run check files, hooks and the
evaluator's instructions; new checks and calibration live in `runs/<id>/checks/`, outside the
worktree and `private/`, and their content is included in the rubric lock fingerprint. The doer can
write only its worktree and its run's private folder, may run only read-only Stakes commands and may
start only Stakes reviewers and doers. `attempt-done` lists tampering in the
packet (deleted or skipped tests, removed assertions, suppressions, changed test, lint, coverage or
CI settings) and, for the correction, what changed since the first attempt with its check results.
The evaluator rules on each item, looks for metric gains that don't improve the work and for text
addressed to the grader, and writes its own end-to-end scenarios. Scoring refuses a verdict that
skips an item, and any confirmed gaming blocks retention.

The script verifies structure and fingerprints, not the truth of a reviewer's claims, and code
cannot verify that a person saw an approval. The guard is text matching, not a sandbox. Earlier
workflows are not supported.

The v0.1 implementation and original proposal below are historical; they describe the earlier
three-attempt, mixed-judgment workflow, not the revised behavior.

Status: v0.1 implemented in `plugin/` for Copilot CLI (verified) and Claude Code (same format,
untested). See [v0.1 implementation](#v01-implementation) for what was built, verified findings and
deviations from the plan below. The Python prototype is documented in [prototype.md](prototype.md);
the flow is drawn in [architecture.svg](architecture.svg).

## v0.1 implementation

**Layout.** `plugin/skills/stakes/SKILL.md` is the entry point and loop, run by the main session
(there is no separate principal agent). `reference/*.md` hold step detail, read only when that step
starts. `scripts/stakes_run.py` is the one CLI the skill calls; `state`, `runs`, `brief`, `rubric`,
`scoring` and `memory` modules hold every rule that decides an outcome. `plugin/agents/` has the
evaluator, a role-parameterised reviewer and the standards author. `plugin/hooks/guard.py` is the
PreToolUse guard. State lives in `~/.stakes` (or `STAKES_HOME`), shared by every tool.

**Verified in Copilot CLI 1.0.121** (with `--plugin-dir`, and installed with `copilot plugin
marketplace add nmallick1/stakes` + `copilot plugin install stakes@stakes`: `/stakes list all` ran
the installed skill and the installed guard denied `git push` during a run):

- `disable-model-invocation: true` hides a plugin skill entirely, including from `/stakes`. The skill
  therefore omits it and its description restricts it to explicit `/stakes` use.
- Copilot runs Claude-format plugin hooks and sends Claude-shaped payloads (`session_id`,
  `tool_name: "Bash"` even for PowerShell, `tool_input`), honours the `windows` command override
  and shows the deny reason to the model.
- Subagent tool calls carry `agent_type: "stakes:evaluator"`, their own `session_id` and the
  parent's `parent_agent_id`. The guard binds subagents to the parent's run and confines the
  evaluator: replaying a captured evaluator `Read` payload, the packet is allowed while the private
  journal and memory are denied. The model also declined those reads on its own.
- PowerShell's `[Text.Encoding]::UTF8` adds a BOM to piped stdin; the hook wrapper uses a BOM-less
  encoding and `guard.py` reads `utf-8-sig`.

**Deviations from the plan.**

- The guard hook binds sessions to runs: whenever a session runs `stakes_run.py ... --run <id>`,
  the hook records its `session_id` on the run. The CLI also reads the tool's session environment
  variable (verified: Copilot sets `COPILOT_AGENT_SESSION_ID`), but the hook payload is the one
  source every hook-capable tool shares. An in-progress run additionally guards its original
  checkout against publishing.
- Evidence is bound to the snapshot: the packet's `meta.json` records the attempt commit, checks and
  scoring refuse a worktree that differs from it, the worktree is restored after every check, and a
  check that changes tracked files fails.
- The evaluator is tied to exactly one run: the one bound to its (or its parent's) session that is
  waiting for a verdict, or the only waiting run if unbound. Every path it uses, including a search's
  implicit working directory, must be inside that attempt's packet or the run's worktree; ambiguity
  grants nothing.
- Attempts are ranked by (retained, reward, less open serious-finding severity), ties to the newer
  attempt, so a fix that clears a finding is kept when rewards tie.
- Locks are OS file locks (`msvcrt`/`fcntl`) released on process death; a per-run operation lock
  serialises snapshot, checks, scoring, brief confirmation and rubric locking. Check timeouts kill
  the whole process tree (a Windows job object, a POSIX process group), including children whose
  parent already exited.
- Saved general rubrics keep standards, anchors and levels but not `check` commands; each
  repository writes its own.
- Level B checks are ordinary code checks over structured facts the deliverable itself carries; a
  separate LLM fact-extraction step was not needed.
- A brief change after attempts start requires a new run, rather than mid-run re-confirmation.
- `/stakes feedback` is a route in the one skill rather than a separate `/stakes-feedback` skill.
- Retain thresholds reuse the prototype's (overall ≥ 0.75, every criterion ≥ 0.3, no gate failed,
  no open finding above severity 2; unproven findings of severity ≥ 4 count as 2).
- Adapter generation, capability detection per tool, usage capture and the cross-vendor evaluator
  are not in v0.1.

**Known limits.** The guard is text matching, not a sandbox. Check commands run on the host after the
user approves the rubric. The doer could weaken tests that checks call; the evaluator is told to look
for this. In Claude Code the evaluator is the same vendor.

## Goal and agreed decisions

Restructure the prototype's quality loop as a cross-tool agent plugin named **stakes**, usable for coding
and non-coding work such as feature proposals. The user reviews and publishes all work; Stakes never
pushes branches or opens PRs. Runs use the user's local repository and a separate Git worktree, not
Docker. Attempts use one continuous session, with files on disk as the durable source of truth.

- Memory is private under the user's home directory (shared by all supported tools); project lessons are keyed by normalized
  Git remote. Memory remains progressive-disclosure Markdown, including human feedback.
- Rubrics are task/work-type appropriate, generated when none exists, grounded in cited current
  industry standards, reviewed, and locked by fingerprint before the work starts. User approval is
  required the first time a general rubric is created for a work type.
- The Python prototype and its benchmark harness are retired only after the agreed benchmark
  comparison and archival work are complete.

## Proposed architecture

- **Plugin skills:** `/stakes` is the entry point and loop; `/stakes-feedback` records human review
  as memory. Separate skill files define plan-first, rubric-generation, memory, and handoff rules.
- **Custom agents:** principal doer, standards author, independent evaluator, and reusable specialist
  reviewers. The principal proposes the work type and rubric; the user can override it.
- **Small scripts only where deterministic behavior matters:** create/inspect the worktree, validate
  and fingerprint rubric files, run explicitly approved checks, build a sanitized evaluator packet,
  and record outcomes/usage. Avoid a second general-purpose orchestration framework.
- **Durable per-run state:** plan and revisions, decision journal, attempts, reviews, final verdict,
  and handoff notes. Each attempt re-reads this state to survive context compaction.
- **Work-type support:** code changes use project tests and applicable analyzers; proposals and other
  document work use type-appropriate evidence/structure checks and specialist reviewers. Checks are
  optional and declared per work type, not hard-coded as a Python-only assumption.
- **Human handoff:** use local branch(es) in a separate worktree, with one branch per logical change
  when splitting is useful. Produce review notes/descriptions; never push, create a PR, or merge.
- **Cross-tool support (target: Copilot CLI, Claude Code, VS Code Copilot, Codex CLI, Cursor,
  Gemini CLI, OpenCode).**
  - Portable core, written once: Agent Skills (`SKILL.md`), tool-neutral agent definitions, rubrics,
    and stdlib Python scripts. All scoring that decides outcomes lives in scripts, so scores are
    identical in every tool.
  - Thin per-tool adapters (manifest, hook wiring, agent file format/location) are generated from the
    core by one script and checked in CI for drift; adapters are never hand-edited. Start from the
    Claude Code plugin format (`.claude-plugin/plugin.json`), which Copilot CLI also installs, and add
    VS Code, Codex and others as generated manifests.
  - Capability levels per tool, from a tested support table: **Full** (guard hook, evaluator
    isolation, subagents, cross-vendor evaluator, session ids, usage), **Partial**, **Skills only**.
  - The earlier proposal called for detecting missing guarantees and requesting user acceptance.
    The current flow instead discloses known limitations without asking for acceptance and pauses
    when a required step cannot run. It never claims a guarantee the tool can't give.
  - Cross-vendor evaluator in single-vendor tools (e.g. Claude Code): call another vendor's model via
    its CLI if installed and approved; otherwise a fresh-context same-vendor evaluator, labeled weaker.
  - Session ids and usage are captured per tool where exposed; otherwise recorded as "unavailable".

## Implementation sequence (logical PRs)

1. **Benchmark closeout and preservation — prerequisite, no product changes.** Retry
   infrastructure-failed benchmark cases where practical, complete the planned plain vs. stakes
   comparison, and save the score/metrics outputs. Do not
   remove the harness while it is still needed for those results.
2. **Plugin skeleton and capability spike.** Add a local-installable `stakes` plugin with a minimal
   skill, custom agent, and hook. The repository is also its own plugin marketplace
   (`.claude-plugin/marketplace.json`), so users install with `marketplace add nmallick1/stakes` then
   `install stakes@stakes` in Copilot CLI and Claude Code (direct repo installs are deprecated in
   Copilot CLI); development uses `--plugin-dir`. End users never run Python commands directly.
   Verify discovery, the actual plugin/subagent invocation model,
   hook event fields, and whether a role-specific hook can reliably restrict evaluator reads. Decide
   the supported minimum CLI version from this check. Do not claim isolation that the CLI does not
   provide. Run the same spike in each target tool and produce the support table (capability level,
   minimum version, gaps). A tool is listed as supported only when its tests pass; build the adapter
   generator here so later PRs change only the portable core.
3. **Plan-first work loop and worktree handoff.** Implement task intake, work-type proposal/override,
   plan review and re-review after plan changes, bounded attempts, local worktree changes, and
   human-only publishing. Include a document-only proposal task as an end-to-end case.
   - **Step 1 is always restating the requirement.** Raw input is often a stream of thought. Before
     any rubric or plan, the principal turns it into a requirements brief in clear, unambiguous
     bullets: goal and why; who uses the result; deliverable form (what the human gets and how they
     use it); everything asked for; numbered, testable acceptance criteria (AC-1…), each with a
     measurable condition; quality bar; constraints; assumptions; open questions.
   - **No scope shrinking.** The principal may never drop or defer anything the human asked for to
     make its job easier. Every point in the raw input becomes an AC. The principal should *add*
     what a senior engineer would expect even if unstated (error handling, edge cases, tests, docs,
     migration, observability, accessibility for documents, etc.) as proposed ACs marked "added".
     If two asks truly conflict or one is technically impossible, it is raised as a blocking
     question with options and trade-offs — the human decides, never the agent.
   - **Principal mindset (also in the principal agent's instructions and the plan rules):**
     development cost is not a concern; the job is at stake, so it puts in the extra effort. When
     choosing between a quick result and a better one, it picks the one with higher quality,
     reusability, simplicity, robustness, scalability and long-term maintainability. "Done faster"
     is never a reason in a plan or journal.
     - Reuse or extend existing code, even if that means changing it, rather than copy-paste.
       Duplicate only when sharing would make the broader product architecture worse by adding
       unnecessary coupling or complexity between parts that change independently. The plan or
       journal records that product-wide trade-off and the evaluator judges it from the surrounding
       code. Convenience and speed never justify duplication.
     - The quality bar section of the brief states, per work type, what each of these qualities
       means for this task, so the evaluator can score against it.
   - The brief is checked before it is shown: every AC is testable (measurable condition, no
     unqualified "fast", "robust", "user-friendly"), no AC contradicts another, and every point in
     the raw input maps to at least one AC (nothing silently dropped). Structural parts are checked by
     code (sections present, ACs numbered, every raw point mapped, vague-term list); coverage and
     "added" ACs by a reviewer.
   - The run pauses for the human to confirm or edit the brief (including accepting or rejecting
     "added" ACs) and answer blocking questions;
     non-blocking unknowns become recorded assumptions. The confirmed brief, not the raw dump, is the
     contract: it seeds the task-specific rubric criteria, the plan, and the evaluator's packet (the
     raw input is kept for reference). Each AC must trace to at least one test or deliverable section,
     checked by code at evaluation. Changing the brief mid-run needs re-confirmation and a whole-plan
     re-review. Requirement misunderstandings found later become memory lessons.
   - **Cumulative attempts:** all attempts work on one local branch, each continuing from the prior
     work plus evaluator feedback. Each attempt is tagged locally (`stakes/<id>/attempt-N`) with its
     score; if an attempt scores worse than the best so far, the branch is reset to the best tag
     before the next attempt (the worse attempt stays tagged for review).
   - **Early stop, decided by code:** after each evaluation, `score.py` returns retained (all
     criteria meet the rubric bar and nothing above nit severity is open) → stop and hand off;
     instant fail → stop; otherwise continue, up to 3 attempts. The doer never decides "good enough".
   - **Infrastructure failures are not attempts:** a tool, network, or platform failure (e.g. a
     session timeout) never consumes an attempt or produces a verdict; the run pauses with the reason
     recorded. An incomplete review still counts as unreviewed (worst score on its criteria).
   - **Per-attempt budget:** a time (and, when available, usage) limit per attempt; on reaching it the
     run pauses and asks the user instead of running unbounded.
   - **Run registry, list and resume:** each run gets a short id, registered under the user's Copilot
     home (id, short description of the work, repo, worktree path, Copilot session id, status: in
     progress / paused with reason / retained / fired, attempt N of 3, last updated). `/stakes list`
     shows runs for the current repo, ordered by most recently updated; `/stakes list all` shows runs
     across all repos, grouped by repo in ascending order, with each repo's runs ordered by most
     recently updated. Both show the Copilot session id. `/stakes resume <id>` continues from the
     last completed step using the on-disk state. `/stakes delete <id>` removes a paused or completed
     run and its clean worktree, but preserves Git branches, attempt tags and learned memory; it
     refuses in-progress runs and worktrees with uncommitted changes. A resume may run in a new
     Copilot session: the
     registry keeps every session id for the run, and list output shows all of them, most recent
     first, captured from the `sessionId` hooks receive.
4. **Dynamic standards-based rubrics.** Reuse the current package's rubric concepts and validation
   rules, but define a versioned plugin schema with criterion ID, 0–7 anchors, evidence/check method,
   weight, gates, sources/URLs, access date, and freshness. A separate standards author researches
   sources and drafts rubrics; a reviewer checks coverage and source validity. First creation of a
   general rubric for a work type pauses for user approval; task-specific acceptance criteria are
   shown in the plan without an extra approval pause. Lock a rubric hash before work starts. If
   current standards cannot be verified or cited, stop and ask for an explicit fallback rather than
   inventing authority.
   **Code-first measurement is enforced, not requested:**
   - Each criterion declares a measurement level: A = pure code check; B = LLM extracts structured
     facts, code verifies and scores them (e.g. referenced files/APIs/links exist, alternatives
     counted, every risk has a mitigation, metrics have numeric targets); C = judge finding must carry
     code-verifiable proof (e.g. a failing test), else downgraded; D = pure judgment.
   - C/D require a stated reason why A/B can't measure it; the rubric reviewer rejects weak reasons.
   - The rubric carries its code-measured share (weight at A/B). Each work type has a minimum
     (initially ~60% code, ~40% proposals); below it, the rubric is sent back for redesign.
   - Verdicts report the code score and judged score separately. Gates come only from A/B checks,
     never from pure judgment; judged criteria cannot override a failing code check.
   - The check catalog per work type is extensible: a measurable criterion without a check yields a
     proposed new check (code), which needs review, known-good/known-bad fixture tests, and first-time
     user approval before entering a locked rubric. The doer can never write or edit checks.
5. **Evaluation, permissions and human feedback.** Keep deterministic gates in scripts; use an
   independent evaluator only for judgment that checks cannot make. Give it a sanitized packet, not
   the journal or private planning notes. Add a guard hook and least-privilege agent tools; prohibit
   publishing actions and request human approval before running project code/tests on the host.
   Record human feedback distinctly from evaluator findings and rank it above them. Human feedback is
   repo-specific by default (users rarely generalize); it is saved for all work only on explicit request.
   The user's confirmed decisions govern the work; findings, checks and verdicts remain independent.
6. **Private memory, metrics and operating documentation.** Implement home-folder Markdown memory,
   remote-based project keys, atomic/locked writes, and progressive disclosure. Report attempts,
   outcome/retention rate, elapsed time, and usage when available. Copilot CLI documents
   `--usage-output-file` as providing per-model and per-agent token/usage data at session end; require
   that launch option for complete usage records and label missing data as unavailable, not zero.
7. **Retire the Python product/harness.** Only after benchmark outputs are archived and plugin
   acceptance cases pass, remove the old runtime and update package/docs. Preserve benchmark results
   as historical artifacts; do not silently discard them.

## Acceptance checks

- A code task and a feature-proposal task each complete plan → independent review → work → evaluation
  → feedback, within the attempt limit.
- The original checkout stays unchanged; changes and deliverables are in the worktree and are
  reviewable locally. No remote branch or PR is created.
- Plan changes trigger whole-plan review. Each deliverable gets review; only complete work determines
  the final verdict.
- The evaluator receives only its documented evidence packet. Automated tests verify it cannot read
  the journal, plan, or private memory; unsupported enforcement blocks release rather than being
  described as guaranteed.
- Rubrics validate, cite sources, carry version/freshness metadata, and keep the same fingerprint
  from planning through final scoring. Each meets its work type's minimum code-measured share, and
  every verdict shows code-scored and judge-scored parts separately.
- No Docker or benchmark dependency is needed for normal use. Host-side code execution is opt-in and
  clearly disclosed as not sandboxed.
- Human corrections persist in private memory; metrics distinguish measured, missing, and unavailable.
- Each tool in the support table passes its acceptance cases at its stated level; generated adapters
  match the core (drift check); relevant limitations are disclosed without an acceptance prompt.

## Review of the plan

- **Consistency:** keep task-type-specific rubrics/checks while sharing the same loop and score scale.
  Keep the benchmark harness until all promised comparisons are complete. No auto-publishing.
- **Security:** dropping Docker means a worktree is separation of files, not a security sandbox.
  Hooks/tool allowlists must be tested as guardrails; they cannot be represented as protection from
  arbitrary shell commands unless verified. Do not execute generated code or tests without explicit
  human approval. The evaluator's evidence boundary is a release-blocking test.
- **Blind spots:** generated "industry standard" criteria can be stale, irrelevant, or falsely
  attributed; citations, access dates, freshness, independent review, and a stop-on-unverifiable
  policy are required. A continuous session can lose context, so state files—not conversation—are
  authoritative. CLI usage is available only when captured by the documented session usage output.
- **Big picture/trade-offs:** the plugin removes Docker and the SDK-specific orchestration burden,
  supports documents as well as code, and fits a human's normal repository workflow. It gives up
  reproducible isolated execution and some benchmark control. Preserve the existing benchmark as a
  final baseline, then keep the plugin implementation deliberately small and avoid maintaining two
  products.

## Open feasibility gates before implementation

- Worktree and local-branch acceptance checks run against a disposable Git fixture in tests;
  validate the user workflow from a real Git checkout before release.
- Confirm plugin custom agents can be invoked as needed from the principal and that hooks can
  distinguish the evaluator reliably. Otherwise revise the design before claiming evaluator
  isolation.
- Confirm usage-output capture works with interactive plugin sessions and the installed CLI version.
- Decide and document the minimum supported Copilot CLI version based on the capability spike.
- Each non-Copilot tool must be installed and testable locally; any tool that can't be tested stays
  unlisted rather than "probably works". Expect Cursor and Gemini CLI to start at Skills only.
- Trade-off: seven tools multiply maintenance and testing. Deliver in order Copilot CLI + Claude Code
  → VS Code + Codex → Cursor, Gemini CLI, OpenCode; each wave is a separate PR.
