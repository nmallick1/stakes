"""The plan-first PiP arm (planning.py) and its work journal, with stub planners and reviewers."""
import re
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from stakes import (CODE_TEAM, PLAN_TEAM, EvalEngine, Finding, Journal, Memory, Note, Plan, PlanningAgent,
                               PullRequest)
from stakes.simulation import Defect, SimulatedDoer, SimulatedReviewer, simulated_rubric


def prs(*ids):
    return tuple(PullRequest(i, f"title {i}", f"delivers {i}") for i in ids)


class Planner(SimulatedDoer):
    """A simulated doer that plans: each plan has `pr_ids`; `replan`: (PR ids, new PR ids) to change the
    plan while coding any of those PRs."""

    def __init__(self, defects, events, pr_ids=("PR-1", "PR-2"), replan=None):
        super().__init__(defects)
        self.events, self._pr_ids, self._replan = events, pr_ids, replan
        self.plans = []  # (previous plan, code it builds on)

    def plan(self, brief, previous, code):
        self.plans.append((previous, code))
        self.events.append("plan")
        return Plan(f"plan {len(self.plans)}", prs(*self._pr_ids), change="revised" if previous else "")

    def do(self, brief, previous):
        pr = re.search(r"# Now: deliver (\S+),", brief.prompt)[1]
        self.events.append(f"do {pr}")
        artifact = super().do(brief, previous)
        if self._replan and pr in self._replan[0]:
            artifact = replace(artifact, replan=Plan("changed plan", prs(*self._replan[1]), change="split it"))
        return artifact

    def reflect(self, brief):
        self.reflection = brief.prompt
        return (Note("planning", "one PR suits a small fix"),)


class Recorder:
    """Records what each reviewer saw; a plan reviewer blocks on the first `blocks` plans it sees."""

    def __init__(self, events, name, inner=None, blocks=0):
        self.events, self.name, self._inner, self._blocks = events, name, inner, blocks
        self.seen = []

    def review(self, role, artifact):
        self.seen.append(artifact)
        self.events.append(self.name)
        if self._inner:
            return self._inner.review(role, artifact)
        revisions = sorted({a.revision for a in self.seen})
        if role.name == "consistency" and revisions.index(artifact.revision) < self._blocks:
            return [Finding(role.name, "repeat_pr_risk", 5, "no definition of done")]
        return []


class Evaluator:
    def __init__(self, engine):
        self._engine, self.rubric, self.seen = engine, engine.rubric, []

    def evaluate(self, submission):
        self.seen.append(submission)
        return self._engine.evaluate(submission)


class PlanningAgentTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.work = Path(self._dir.name) / "plan"
        self.events = []

    def tearDown(self):
        self._dir.cleanup()

    def agent(self, defects=(), *, blocks=0, **kwargs):
        planner = kwargs.pop("planner", None) or Planner(defects, self.events)
        team = SimulatedReviewer(defects)
        self.final = Recorder(self.events, "review", team)
        self.interim = Recorder(self.events, "interim", team)
        self.plan_reviewer = Recorder(self.events, "plan review", blocks=blocks)
        self.evaluator = Evaluator(EvalEngine(simulated_rubric(defects)))
        return planner, PlanningAgent(planner, self.final, self.evaluator, CODE_TEAM, plan_team=PLAN_TEAM,
                                      plan_reviewer=self.plan_reviewer, interim_reviewer=self.interim,
                                      work_dir=self.work, **kwargs)

    def test_plan_is_reviewed_before_any_code_then_prs_are_built_in_order(self):
        _, agent = self.agent()
        outcome = agent.run("add search")

        self.assertTrue(outcome.retained)
        first_code = self.events.index("do PR-1")
        self.assertEqual(self.events[:2], ["plan", "plan review"])
        self.assertEqual(self.events[:first_code].count("plan review"), len(PLAN_TEAM))
        self.assertNotIn("interim", self.events[:first_code])
        self.assertLess(first_code, self.events.index("do PR-2"))
        # PR-1 is reviewed as an interim PR, PR-2 as the complete work.
        self.assertTrue(all("PR-1" in a.context and "not a defect yet" in a.context for a in self.interim.seen))
        self.assertTrue(self.final.seen and all("final PR" in a.context for a in self.final.seen))
        self.assertEqual({p.name for p in self.work.iterdir()}, {"plan.md", "plan-r1.md", "journal.md"})

    def test_only_the_complete_work_is_evaluated_and_never_with_the_plan_or_journal(self):
        _, agent = self.agent()
        agent.run("add search")

        self.assertEqual(len(self.evaluator.seen), 1)
        artifact = self.evaluator.seen[0].artifact
        self.assertEqual((artifact.context, artifact.replan), ("", None))
        self.assertIn("plan r1: first draft", (self.work / "journal.md").read_text(encoding="utf-8"))

    def test_blocking_plan_findings_revise_the_plan_and_what_stays_open_is_carried_into_the_code(self):
        planner, agent = self.agent(blocks=5, max_plan_reviews=2)
        outcome = agent.run("add search")

        self.assertEqual(self.events.count("plan"), 2)  # capped: the second review's findings are carried
        self.assertEqual(planner.plans[1][0].revision, 1)  # revises the reviewed plan
        self.assertTrue(all("no definition of done" in prompt for prompt in planner.prompts))
        # The plan's findings are the team's business: the evaluator never sees the plan, even through them.
        self.assertNotIn("no definition of done", {f.summary for f in outcome.history[0].submission.disclosed_risks})

    def test_a_planning_perspective_the_doer_narrowed_away_is_restored(self):
        class Narrowing(Planner):
            def staff(self, brief, standing_team):
                return tuple(replace(r, owns=frozenset({"big_picture"})) if r.name == "big_picture" else r
                             for r in standing_team)

        _, agent = self.agent(planner=Narrowing((), self.events))
        agent.run("add search")
        owners = {}
        for role in agent._now.plan_team:
            for criterion in role.owns:
                owners.setdefault(criterion, []).append(role.name)
        self.assertEqual(owners["reuse"], ["big_picture_restored"])
        self.assertEqual(owners["big_picture"], ["big_picture"])

    def test_a_plan_change_while_coding_is_reviewed_as_a_whole_and_delivered_prs_stay(self):
        planner = Planner((), self.events, replan=({"PR-2", "PR-9"}, ("PR-9", "PR-2", "PR-3")))
        _, agent = self.agent(planner=planner, max_replans=1)
        agent.run("add search")

        change = self.events.index("plan review", self.events.index("do PR-2"))
        self.assertLess(change, self.events.index("do PR-3"))
        self.assertIn("split it", self.plan_reviewer.seen[-1].content)
        plan = (self.work / "plan.md").read_text(encoding="utf-8")
        self.assertIn("- PR-1 [delivered]", plan)
        self.assertLess(plan.index("PR-1 ["), plan.index("PR-2 ["))
        self.assertNotIn("PR-9 [", plan.split("PR-2 [")[0])  # a new PR never goes before delivered work
        journal = (self.work / "journal.md").read_text(encoding="utf-8")
        self.assertIn("plan r2: split it", journal)
        self.assertIn("plan change ignored", journal)  # the doer keeps replanning past its limit

    def test_a_retry_builds_on_the_best_work_and_its_plan(self):
        defects = (Defect("hidden", "big_picture", 6, visible_to_team=False),)
        planner, agent = self.agent(defects)
        outcome = agent.run("add search")

        self.assertEqual(len(outcome.history), 2)
        previous, code = planner.plans[-1]
        self.assertEqual([pr.id for pr in previous.prs], ["PR-1", "PR-2"])
        self.assertIs(code, outcome.history[0].submission.artifact)
        self.assertIn("do PR-3", self.events)  # nothing left in the plan: finishing the work becomes a PR
        self.assertTrue(outcome.retained)

    def test_reflection_reaches_durable_memory_scoped_to_the_project(self):
        memory = Path(self._dir.name) / "memory"
        planner, agent = self.agent(memory_dir=memory, project="acme/search")
        agent.run("add search")

        self.assertIn("plan r1", planner.reflection)
        loaded = Memory.load(memory, "acme/search")
        self.assertEqual([e.text for e in loaded.topics["planning"]], ["one PR suits a small fix"])


class JournalTests(unittest.TestCase):
    def test_entries_are_appended_and_corrections_name_what_they_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Journal(Path(directory) / "j" / "journal.md", "task")
            journal.stage = "attempt 1, PR-1"
            first = journal.add("assumption", "the cache is global")
            self.assertEqual(journal.add("assumption", "the cache is per process", replaces=first), "J-2")
            self.assertIn("- J-2 [attempt 1, PR-1] assumption (replaces J-1): the cache is per process", journal.text())
            for kind, text, replaces in (("guess", "x", ""), ("decision", " ", ""), ("decision", "x", "J-9")):
                with self.subTest(kind=kind, text=text, replaces=replaces), self.assertRaises(ValueError):
                    journal.add(kind, text, replaces)


if __name__ == "__main__":
    unittest.main()
