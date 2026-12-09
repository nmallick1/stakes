"""Plan-first PiP: the principal engineer's workflow. Before any code, the doer plans how it will
deliver the complete work, as one or more logically grouped PRs, and a team it staffs reviews the plan.
Only then does it code, PR by PR, each PR reviewed by its code team. Only the final deliverable of
an attempt is evaluated; the PRs are how the work is managed, not what it is judged on.

    plan -> plan review (whole plan; up to N rounds) -> for each PR: code -> review -> revise
         -> evaluate the complete work

- The plan is checkable (definition of done, per-PR verification, scope, risks) and sized to the task.
- It lives: if coding shows the plan is wrong, the doer changes it, and the changed plan is reviewed as a
  whole before coding goes on, since a change in one place can contradict another. Delivered PRs never
  change, and plan changes per attempt are capped.
- Every PR must leave the system working. PRs before the last are reviewed for that and for their own
  scope (`interim_reviewer`); the last with the full reviewer, as the complete work.
- A retry builds on the best attempt so far together with the plan behind it, updated with the feedback.
- Decisions and assumptions go into the work journal as they are made (see journal.py), for the doer
  and its team; never for the evaluator, which sees exactly what it sees in the other arms.
- After the challenge the doer condenses what it learned into durable memory (`reflect`).
"""
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Optional, Protocol, Sequence, Union

from .agent import Doer, PipAgent
from .domain import Artifact, Brief, Finding, Note, Outcome, Plan, PullRequest, Submission, dedupe
from .journal import Journal
from .memory import Memory
from .roles import Role, uncovered, validate_roles
from .team import Review, Reviewer, convene

log = logging.getLogger(__name__)
BriefFor = Callable[[Sequence[Finding]], Brief]

PLANNING = """# Plan before you code
No code until your plan has been reviewed. Time spent planning now saves mistakes later.
- Size the plan to the task: a small fix gets a short plan and one PR. Split the work into several PRs only
  when that makes it easier to review and safer to land. PRs are how the work is delivered; the complete work
  is what you are judged on, so never lose sight of it.
- Make the plan checkable: the definition of done for the complete work; for each PR, what it delivers and how
  that is verified (e.g. the tests that fail today and pass after it); what is out of scope; the main risks
  and how each is handled.
- Every PR must leave the system working: it builds and every test passes.
- Read the code and reproduce the problem before you decide. Do not write code yet.
- Record each decision, assumption and open question in your work journal as you make it."""


class Planner(Doer, Protocol):
    def plan(self, brief: Brief, previous: Optional[Plan], code: Optional[Artifact]) -> Plan:
        """Draft the plan (`previous` is None) or return the complete revised one, with `change` saying
        what changed and why. `code`: the work so far that the plan builds on (None: the untouched
        project). Planning changes no code."""

    def reflect(self, brief: Brief) -> Sequence[Note]:
        """Durable lessons from a finished challenge (see the brief), for memory."""


@dataclass
class _Attempt:
    """Where one attempt stands. Delivered PRs are fixed: a plan change can only reshape what is left."""
    brief: BriefFor
    carried: tuple[Finding, ...]  # findings every PR must address: the evaluator's and the plan's
    plan: Optional[Plan] = None
    delivered: list[PullRequest] = field(default_factory=list)
    current: Optional[PullRequest] = None
    plan_team: tuple[Role, ...] = ()
    replans: int = 0
    replanned: dict[Artifact, tuple[Finding, ...]] = field(default_factory=dict)
    code_findings: tuple[Finding, ...] = ()  # the latest code review's, without any plan findings


class PlanningAgent(PipAgent):
    def __init__(self, doer: Planner, reviewer: Reviewer, evaluator, team: Sequence[Role], *,
                 plan_team: Sequence[Role], plan_reviewer: Reviewer, work_dir: Union[str, Path],
                 interim_reviewer: Optional[Reviewer] = None, max_plan_reviews: int = 2, max_replans: int = 2,
                 **kwargs) -> None:
        """As PipAgent, plus: `plan_team`: the standing team that reviews plans, e.g. rubrics.PLAN_TEAM;
        the doer staffs each plan review from it, and any perspective it drops is added back.
        `plan_reviewer`: reviews a plan (the artifact's content). `interim_reviewer`: reviews PRs before
        the last (default: `reviewer`). `work_dir`: where the plan (plan.md, plan-rN.md) and the work
        journal (journal.md) are kept, outside any deliverable. `max_plan_reviews`: reviews per plan
        before coding starts anyway, its open findings carried into the coding. `max_replans`: plan
        changes per attempt once coding has started."""
        super().__init__(doer, reviewer, evaluator, team, **kwargs)
        if not plan_team or max_plan_reviews < 1 or max_replans < 0:
            raise ValueError("a plan team, max_plan_reviews >= 1 and max_replans >= 0 are required")
        validate_roles(plan_team, self._rubric)
        self._planner = doer
        self._plan_team = tuple(plan_team)
        self._plan_reviewer = plan_reviewer
        self._interim_reviewer = interim_reviewer or reviewer
        self._work_dir = Path(work_dir)
        self._max_plan_reviews = max_plan_reviews
        self._max_replans = max_replans
        self._plans: dict[Artifact, Plan] = {}  # each submitted artifact and the plan it was delivered by
        self._plan_revisions = 0
        self._journal: Optional[Journal] = None
        self._now: Optional[_Attempt] = None
        self._task = ""

    def run(self, task: str) -> Outcome:
        self._task = task
        self._journal = Journal(self._work_dir / "journal.md", task)
        return super().run(task)

    # --- one attempt ---------------------------------------------------------------------------------

    def _attempt(self, brief: BriefFor, evaluator_feedback: Sequence[Finding], previous: Optional[Artifact],
                 memory: Memory) -> tuple[Submission, tuple[Role, ...]]:
        iteration = brief(()).iteration
        prior = self._plans.get(previous) if previous is not None else None
        now = self._now = _Attempt(brief, tuple(evaluator_feedback), delivered=list(prior.prs) if prior else [])
        self._journal.stage = f"attempt {iteration}, planning"
        planning = self._planning_brief
        now.plan_team = self._staff_plan_review(planning(evaluator_feedback), memory)
        plan = self._accept(self._planner.plan(planning(evaluator_feedback), prior, previous))
        _, open_findings = self._review_plan(plan, previous)
        now.carried = dedupe([*evaluator_feedback, *open_findings])

        team = self._staff(self._coding_brief(now.carried), memory)
        artifact, submission = previous, None
        while (pr := self._next()) is not None:
            now.current = pr
            self._journal.stage = f"attempt {iteration}, {pr.id}"
            submission = self._build(self._coding_brief, now.carried, artifact, team)
            artifact = submission.artifact
            now.delivered.append(pr)
            now.current = None
        # Only the work is submitted, disclosing what PipAgent's would: the evaluator's feedback, the final
        # review's findings and the doer's own risks. Plan findings and earlier PRs' reviews stay with
        # the team: they describe the plan, and the evaluator never sees the plan.
        final = replace(artifact, replan=None, context="")
        self._plans[final] = now.plan
        disclosed = dedupe([*evaluator_feedback, *now.code_findings, *artifact.risks])
        return Submission(final, disclosed, submission.unreviewed), team

    def _next(self) -> Optional[PullRequest]:
        done = {pr.id for pr in self._now.delivered}
        return next((pr for pr in self._now.plan.prs if pr.id not in done), None)

    def _is_last(self) -> bool:
        done = {pr.id for pr in self._now.delivered} | {self._now.current.id}
        return all(pr.id in done for pr in self._now.plan.prs)

    def _review(self, team: Sequence[Role], artifact: Artifact) -> Review:
        """Review a PR's revision. A plan change it carries is reviewed first, as a whole, and what that
        review leaves open blocks like any other finding, so no further code is written on a plan that
        has not been reviewed."""
        plan_findings = self._replan(artifact)
        last = self._is_last()
        review = convene(team, self._reviewer if last else self._interim_reviewer,
                         replace(artifact, replan=None, context=self._team_context(last)), self._review_timeout_s)
        self._now.code_findings = tuple(review.findings)
        return Review(dedupe([*review.findings, *plan_findings]), review.unreviewed)

    def _reflect(self, task: str, outcome: Outcome) -> tuple[Note, ...]:
        last = outcome.history[-1]
        findings = "\n".join(f"- [{f.criterion}, severity {f.severity}] {f.summary}" for f in last.scorecard.feedback)
        prompt = (f"# The challenge is over\nTask: {task}\nYou were {'RETAINED' if outcome.retained else 'FIRED'} "
                  f"after {len(outcome.history)} attempt(s); final overall score {last.scorecard.overall:.0%}.\n"
                  f"What the evaluator found in your final work:\n{findings or '- nothing'}\n\n"
                  f"# Your work journal\n{self._journal.text()}\n"
                  "# Condense what you learned into durable lessons\n"
                  "Return only lessons that will help on future work: 'project' for facts about this project "
                  "(how it is built and tested, its conventions and pitfalls), 'planning' for how you planned "
                  "(what the plan missed or got wrong, how to size and sequence work), 'design' for design "
                  "lessons that apply anywhere. One self-contained sentence each; nothing specific to this "
                  "one task that will not recur.")
        try:
            return tuple(self._planner.reflect(Brief(task, last.iteration, (), prompt)))
        except Exception as error:  # a lost reflection must never lose the challenge's other lessons
            log.warning("reflection failed, so only the evaluator's lessons are kept: %r", error)
            return ()

    # --- the plan ------------------------------------------------------------------------------------

    def _accept(self, plan: Plan) -> Plan:
        """Make `plan` the plan in force: numbered and saved, with its PRs fixed so delivered ones stay as
        delivered, the one in progress is kept, and there is always something left to do."""
        now = self._now
        delivered = {pr.id for pr in now.delivered}
        keep = [*now.delivered, *([now.current] if now.current else [])]
        kept = {pr.id for pr in keep}
        pending = [pr for pr in plan.prs if pr.id not in kept]
        if not pending and now.current is None:
            ids = {pr.id for pr in keep}
            pending = [PullRequest(next(f"PR-{n}" for n in range(len(ids) + 1, len(ids) + 100) if f"PR-{n}" not in ids),
                                   "Finish the complete work",
                                   "Everything the definition of done requires, with every open finding resolved, "
                                   "verified by tests")]
        current = [next((pr for pr in plan.prs if pr.id == now.current.id), now.current)] if now.current else []
        self._plan_revisions += 1
        plan = now.plan = replace(plan, prs=(*now.delivered, *current, *pending), revision=self._plan_revisions)
        text = render(plan, delivered, now.current)
        (self._work_dir / f"plan-r{plan.revision}.md").write_text(text, encoding="utf-8")
        (self._work_dir / "plan.md").write_text(text, encoding="utf-8")
        self._journal.add("decision", f"plan r{plan.revision}: {plan.change or 'first draft'}")
        return plan

    def _review_plan(self, plan: Plan, code: Optional[Artifact]) -> tuple[Plan, tuple[Finding, ...]]:
        """Review the whole plan, revising it while the review blocks, at most `max_plan_reviews` times.
        Returns the plan to code by (also put in force) and the findings its last review left open."""
        now = self._now
        for round_ in range(1, self._max_plan_reviews + 1):
            review = convene(now.plan_team, self._plan_reviewer,
                             Artifact(self._task, render(plan, {pr.id for pr in now.delivered}, now.current),
                                      plan.revision, plan.workspace, context=self._journal.text()),
                             self._review_timeout_s)
            open_findings = review.blocking(self._nit_severity)
            if review.unreviewed:
                self._journal.add("question", f"plan r{plan.revision}: the review of "
                                              f"{', '.join(sorted(review.unreviewed))} did not complete")
            if not open_findings and not review.unreviewed:
                return plan, ()
            if round_ == self._max_plan_reviews:
                return plan, open_findings
            if open_findings:
                plan = self._accept(self._planner.plan(self._planning_brief([*now.carried, *open_findings]),
                                                       plan, code))
        return plan, ()

    def _replan(self, artifact: Artifact) -> tuple[Finding, ...]:
        """A plan change the doer made while coding: reviewed once per revision that carries it."""
        now = self._now
        if artifact.replan is None:
            return ()
        if artifact not in now.replanned:
            if now.replans >= self._max_replans:
                self._journal.add("deviation", f"plan change ignored: the limit of {self._max_replans} per attempt "
                                               f"was reached ({artifact.replan.change})")
                now.replanned[artifact] = ()
            else:
                now.replans += 1
                plan = self._accept(replace(artifact.replan, workspace=artifact.replan.workspace or artifact.workspace))
                _, now.replanned[artifact] = self._review_plan(plan, artifact)
                # Like the first plan's, what its review left open is for every PR from here on.
                now.carried = dedupe([*now.carried, *now.replanned[artifact]])
        return now.replanned[artifact]

    def _staff_plan_review(self, brief: Brief, memory: Memory) -> tuple[Role, ...]:
        """The doer's plan reviewers; any planning perspective it dropped is added back, since a plan
        review that skips one is no review of it."""
        team = tuple(self._doer.staff(replace(brief, prompt=brief.prompt + "\n# Your plan's reviewers\nThe team "
                                                                           "you staff now reviews your plan, not code.\n"),
                                      self._plan_team))
        validate_roles(team, self._rubric)
        missing = uncovered(team, self._rubric) - uncovered(self._plan_team, self._rubric)
        names = {role.name for role in team}
        for role in self._plan_team:
            if role.owns & missing:
                # Under its own name, unless the doer kept the name for a role it narrowed.
                name = role.name if role.name not in names else f"{role.name}_restored"
                team += (replace(role, name=name, owns=role.owns & missing),)
                names.add(name)
                missing -= role.owns
        return memory.brief(team)

    # --- briefs --------------------------------------------------------------------------------------

    def _planning_brief(self, findings: Sequence[Finding]) -> Brief:
        now = self._now
        base = now.brief(findings)
        revising = ("\n- You are revising your plan: return the complete plan, not a delta. PRs already "
                    "delivered stay as they are; change only what the findings call for."
                    if now.plan or now.delivered else "")
        return replace(base, prompt=f"{base.prompt}\n{PLANNING}{revising}\n", plan=now.plan, journal=self._journal,
                       references=(*base.references, self._work_dir))

    def _coding_brief(self, findings: Sequence[Finding]) -> Brief:
        now = self._now
        base = now.brief(findings)
        pr = now.current or self._next()
        left = self._max_replans - now.replans
        scope = ("It is the final PR: when it is done, the complete work must meet the task and the plan's "
                 "definition of done." if now.current and self._is_last() else
                 "Later PRs deliver the rest, but every PR must leave the system working.")
        section = (f"\n# Your plan (revision {now.plan.revision}; also in {self._work_dir / 'plan.md'})\n"
                   f"{render(now.plan, {p.id for p in now.delivered}, pr)}\n"
                   f"# Now: deliver {pr.id}, {pr.title}\n{pr.delivers}\n{scope}\n"
                   "If the plan turns out wrong, do not force the code to fit it: stop, and return the complete "
                   "updated plan as your plan change, saying what changed and why. It is reviewed as a whole "
                   "before you go on; delivered PRs stay as they are. "
                   f"{f'You can change the plan {left} more time(s) this attempt.' if left else 'You cannot change the plan again this attempt.'}\n"
                   f"# Your work journal (also in {self._journal.path})\n"
                   "Record each decision, assumption, open question and deviation with the journal tool the moment "
                   f"you make it. Reopen the plan and the journal whenever you lose track.\n{self._journal.text()}")
        return replace(base, prompt=base.prompt + section, plan=now.plan, journal=self._journal,
                       references=(*base.references, self._work_dir))

    def _team_context(self, last: bool) -> str:
        now = self._now
        pr = now.current
        scope = ("It is the final PR: the complete work must now meet the task." if last else
                 "Later PRs deliver the rest: what the plan assigns to them is not a defect yet. Regressions, "
                 "failing tests and anything that contradicts the plan are.")
        return (f"This revision delivers {pr.id} ({pr.title}) of the author's plan. {scope}\n\n"
                f"{render(now.plan, {p.id for p in now.delivered}, pr)}\n\n"
                f"The author's work journal (its decisions and assumptions: challenge them):\n{self._journal.text()}")


def render(plan: Plan, delivered: set, current: Optional[PullRequest]) -> str:
    """The plan as its reviewers and the doer read it: the change first, then the whole plan."""
    def status(pr: PullRequest) -> str:
        return "delivered" if pr.id in delivered else "in progress" if current and pr.id == current.id else "to do"
    return "\n".join([
        *([f"## What changed and why\n{plan.change}\n(Review the whole plan: a change in one place can "
           "contradict another.)\n"] if plan.change else []),
        "## The plan", plan.text.strip(), "", "## Pull requests",
        *(f"- {pr.id} [{status(pr)}] {pr.title}: {pr.delivers}" for pr in plan.prs)])
