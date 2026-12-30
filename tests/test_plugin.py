"""Tests for the stakes plugin scripts and guard hook: temporary Git repo and STAKES_HOME, no network or models."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
sys.path.insert(0, str(PLUGIN / "skills" / "stakes" / "scripts"))
sys.path.insert(0, str(PLUGIN / "hooks"))

import brief  # noqa: E402
import guard  # noqa: E402
import memory  # noqa: E402
import proctree  # noqa: E402
import profiles  # noqa: E402
import rubric  # noqa: E402
import runs  # noqa: E402
import scoring  # noqa: E402
import state  # noqa: E402
import stakes_run  # noqa: E402
import tampering  # noqa: E402

def python_command(code):
    prefix = "& " if os.name == "nt" else ""
    return f'{prefix}"{sys.executable}" -c "{code}"'


PASS = python_command("import sys; sys.exit(0)")
FAIL = python_command("import sys; sys.exit(1)")
SOURCE = [{"title": "Guide", "url": "https://example.com/guide", "accessed": "2025-01-31"}]
PEER_REPORTS = {role: f"Independent {role} review: no findings." for role in scoring.CODING_REVIEW_ROLES}

BRIEF = """# Brief: hello
## Goal
- A hello script.
## Users
- Developers.
## Deliverable
- hello.py in the repo.
## Requirements
- R-1: print hello -> AC-1
- R-2: handle a missing name -> AC-2
## Acceptance criteria
- AC-1: running hello.py prints "hello". Verify: test_hello
- AC-2 (added): an empty name prints "hello, stranger". Verify: test_empty_name
## Quality bar
- Under 30 lines, no new dependencies.
## Constraints
- Python 3.10+.
## Assumptions
- None.
## Open questions
- (blocking) Which greeting? Answer: hello
"""

PLAN = """# Plan
## Summary
Implement the agreed greeting.
## Risks and Changes Ahead
- A new hello.py file; nothing existing changes.
## Decisions Made for You
- The greeting is printed to standard output.
## Scope Changes
- Beyond the request: None
- Not delivered: None
## Evidence and Verification
- Current behavior: hello.py does not exist yet; confirmed from the repository tree.
- End-to-end verification: run hello.py locally and read its output.
## Detailed Plan
Implement AC-1 and AC-2 and run their checks.
## Commands
- python hello.py
## Independent Review
The reviewer checked the whole plan; no unresolved findings.
"""
DOER_RECORD = "Ran hello.py locally; it printed hello."
BLOCKING = {"kind": "concrete", "severity": 3, "goal": "AC-1", "text": "Missing output",
            "proof": "work.txt:1 omits output", "impact": "Users cannot see the greeting"}


def verification(passed=True, outcome=None):
    return {"outcome": outcome or ("passed" if passed else "failed"),
            "environment": "local build on the host", "summary": "Used the script as a user.",
            "scenarios": [{"goal": "AC-1", "steps": "Ran hello.py", "observed": "printed hello" if passed else
                           "crashed", "passed": passed}]}


def criterion(cid, level="A", weight=1, **extra):
    c = {"id": cid, "title": cid, "level": level, "weight": weight, "anchors": {"0": "bad", "7": "good"}}
    if level in ("A", "B", "M"):
        c["check"] = PASS
    else:
        c["reason"] = "Needs reading the design in context to judge."
    if level == "M":
        c["points"] = {"0": 0, "7": 10}
    c.update(extra)
    if "ac" not in c:
        c.setdefault("sources", SOURCE)
    return c


class PluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(self._cleanup)
        self.env = unittest.mock.patch.dict(os.environ, {"STAKES_HOME": str(self.tmp / "home")})
        self.env.start()
        self.addCleanup(self.env.stop)
        for name in state.SESSION_ENV:
            os.environ.pop(name, None)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("remote", "add", "origin", "git@github.com:Owner/Repo.git")
        (self.repo / "a.txt").write_text("a\n")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")

    def _cleanup(self):
        subprocess.run(["git", "worktree", "prune"], cwd=self.repo, capture_output=True)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = stakes_run.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def prompt_hook(self, payload):
        return subprocess.run([sys.executable, str(PLUGIN / "hooks" / "pending_approval.py")],
                              input=json.dumps(payload), capture_output=True, text=True, check=True).stdout

    def new_run(self, session="s1", work_type="code", profile="Principal software engineer"):
        task = self.tmp / "task.md"
        task.write_text("print hello, and handle a missing name")
        code, out, err = self.cli("--session", session, "start", "--task-file", str(task), "--description",
                                  "hello script", "--work-type", work_type, "--profile", profile,
                                  "--cwd", str(self.repo))
        self.assertEqual(code, 0, err)
        return json.loads(out)["run"]

    def write_contract(self, run_id, criteria, work_type="code"):
        brief.brief_path(run_id).write_text(BRIEF, encoding="utf-8")
        state.write_json(rubric.rubric_path(run_id), {"work_type": work_type, "criteria": criteria})

    def approve_rubric(self, run_id):
        if rubric.present(run_id, None)["approval_needed"]:
            rubric.approve(run_id, None)

    def approve_plan(self, run_id, plan=PLAN):
        brief.plan_path(run_id).write_text(plan, encoding="utf-8")
        brief.present_plan(run_id, None)
        return brief.confirm_plan(run_id, None)

    def ready_run(self, criteria, profile="Principal software engineer", work_type="code"):
        run = self.new_run(profile=profile, work_type=work_type)
        self.write_contract(run["id"], criteria, work_type)
        self.approve_rubric(run["id"])
        self.approve_plan(run["id"])
        scoring.preflight_checks(run["id"], None)
        return rubric.lock(run["id"], None)

    def snapshot(self, run_id, change="x", name="work.txt"):
        record = state.get_run(run_id)
        (Path(record["worktree"]) / name).write_text(change)
        n = scoring.attempt_done(run_id, None, DOER_RECORD)["attempt"]
        scoring.run_checks(run_id, None)
        if record["work_type"] == "code":
            scoring.attach_reviews(run_id, PEER_REPORTS, None)
        return n

    def judge(self, run_id, n, verdict, verified=True):
        """Write the evaluator's verdict (complete unless the test overrides a part) and score it."""
        criteria = rubric.load(run_id)["criteria"]
        items = state.read_json(scoring.packet_dir(run_id, n) / scoring.TAMPERING, [])
        full = {"attempt": n, "summary": "Independent review complete.",
                "reviewed_criteria": [c["id"] for c in criteria],
                "advisory_scores": {c["id"]: {"score": 6, "reason": "Independent review"}
                                    for c in criteria if c["level"] == "H"},
                "findings": [],
                "tampering": [{"id": i["id"], "ruling": "justified", "reason": "Needed by the task."}
                              for i in items],
                "gaming": []}
        if state.verification_required(state.get_run(run_id)):
            full["verification"] = verification(verified)
        state.write_json(scoring.packet_dir(run_id, n) / scoring.VERDICT, {**full, **verdict})
        return scoring.score(run_id, None)

    def attempt(self, run_id, verdict, change="x", verified=True, name="work.txt"):
        return self.judge(run_id, self.snapshot(run_id, change, name), verdict, verified)


class RunLifecycleTest(PluginTest):
    def test_new_run_waits_for_approvals_before_its_worktree_and_leaves_the_checkout_alone(self):
        run = self.new_run()
        self.assertEqual(run["repo"], "github.com/owner/repo")
        self.assertEqual((run["work_type"], run["profile"]), ("code", "Principal software engineer"))
        self.assertFalse(Path(run["worktree"]).exists())
        self.assertTrue((state.run_dir(run["id"]) / "checks").is_dir())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(run["sessions"], ["s1"])

    def test_list_filters_by_repo_and_shows_every_session_latest_first(self):
        run = self.new_run()
        runs.pause(run["id"], "network down", "s2")
        runs.resume(run["id"], "s3")
        other = self.tmp / "other"
        other.mkdir()
        self.git("init", "-q", cwd=other)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-qm", "i", cwd=other)
        self.assertEqual(runs.list_runs(other, everywhere=False), [])
        code, out, _ = self.cli("list", "--cwd", str(self.repo))
        self.assertIn("sessions: s3, s2, s1", out)
        self.assertIn("github.com/owner/repo", self.cli("list", "--all")[1])

    def test_pause_needs_a_reason_and_finished_runs_cannot_resume(self):
        run = self.new_run()
        with self.assertRaises(runs.StakesError):
            runs.pause(run["id"], " ", None)
        state.update_run(run["id"], lambda r: r.update(status="retained"))
        with self.assertRaises(runs.StakesError):
            runs.resume(run["id"], None)

    def test_delete_removes_finished_run_and_clean_worktree_but_preserves_git_and_memory(self):
        run = self.new_run()
        runs.ensure_worktree(run)
        state.update_run(run["id"], lambda r: r.update(status="retained"))
        tag = f"stakes/{run['id']}/attempt-1"
        self.git("tag", tag, cwd=run["worktree"])
        lesson_path = memory.file_for(run["repo"])
        memory.add("Keep this reusable lesson.", "human", run["repo"])

        code, out, err = self.cli("delete", "--run", run["id"])

        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["deleted"], run["id"])
        self.assertTrue(result["worktree_removed"])
        self.assertTrue(result["memory_preserved"])
        self.assertTrue(result["attempt_tags_preserved"])
        self.assertNotIn(run["id"], state.load_registry())
        self.assertFalse(state.run_dir(run["id"]).exists())
        self.assertFalse(Path(run["worktree"]).exists())
        self.assertEqual(self.git("rev-parse", "--verify", f"refs/heads/{run['branch']}"),
                         run["base"])
        self.assertEqual(self.git("rev-parse", "--verify", f"refs/tags/{tag}"), run["base"])
        self.assertIn("Keep this reusable lesson.", lesson_path.read_text(encoding="utf-8"))

    def test_delete_refuses_in_progress_runs(self):
        run = self.new_run()

        with self.assertRaisesRegex(runs.StakesError, "in-progress run cannot be deleted"):
            runs.delete_run(run["id"])

        self.assertIn(run["id"], state.load_registry())
        self.assertTrue(state.run_dir(run["id"]).exists())

    def test_delete_paused_run_without_worktree(self):
        run = self.new_run()
        runs.pause(run["id"], "waiting for user input", "s1")

        result = runs.delete_run(run["id"])

        self.assertFalse(result["worktree_removed"])
        self.assertNotIn(run["id"], state.load_registry())
        self.assertFalse(state.run_dir(run["id"]).exists())

    def test_delete_refuses_dirty_paused_worktree_without_losing_run(self):
        run = self.new_run()
        runs.ensure_worktree(run)
        state.update_run(run["id"], lambda r: r.update(status="paused", reason="waiting"))
        dirty_file = Path(run["worktree"]) / "unsaved.txt"
        dirty_file.write_text("Keep this work.", encoding="utf-8")

        with self.assertRaisesRegex(runs.StakesError, "uncommitted or untracked"):
            runs.delete_run(run["id"])

        self.assertIn(run["id"], state.load_registry())
        self.assertTrue(dirty_file.exists())
        self.assertTrue(state.run_dir(run["id"]).exists())

    def test_delete_rejects_malformed_and_unknown_ids(self):
        with self.assertRaisesRegex(runs.StakesError, "six lowercase hexadecimal"):
            runs.delete_run("../registry")
        with self.assertRaisesRegex(KeyError, "unknown run id"):
            runs.delete_run("ffffff")

    def test_delete_refuses_runs_needed_by_restart_memory_chain(self):
        original = self.new_run()
        state.update_run(original["id"], lambda r: r.update(status="retained"))
        restarted = runs.restart(original["id"], "s1")
        state.update_run(restarted["id"], lambda r: r.update(status="paused", reason="waiting"))

        with self.assertRaisesRegex(runs.StakesError, "referenced by restarted runs"):
            runs.delete_run(original["id"])

        self.assertIn(original["id"], state.load_registry())
        self.assertIn(restarted["id"], state.load_registry())


class UserResponseTest(PluginTest):
    def prepared_run(self, session="s1"):
        """A run whose rubric has a general criterion never approved before, so it needs the user."""
        run = self.new_run(session=session, profile="Software engineer")
        self.write_contract(run["id"], [criterion("acs", ac=["AC-1", "AC-2"]), criterion("quality", "H")])
        return run

    def test_rubric_presentation_is_bound_to_content_and_revisable(self):
        run = self.prepared_run()
        run_id = run["id"]
        with self.assertRaisesRegex(ValueError, "present the rubric and wait"):
            rubric.approve(run_id, "s1")
        code, out, err = self.cli("--session", "s1", "present-rubric", "--run", run_id)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertTrue(shown["approval_needed"])
        self.assertEqual(shown["paths"]["rubric"], str(rubric.rubric_path(run_id)))
        self.assertEqual(shown["run"]["reason"], state.WAITING_RUBRIC)
        self.assertIn("waiting for the user's reply", shown["next"])
        message = json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"]
        self.assertIn(f"{run_id} has a rubric", message)
        self.assertEqual(self.prompt_hook({"session_id": "other"}), "")
        data = rubric.load(run_id)
        data["criteria"][1]["weight"] = 2
        state.write_json(rubric.rubric_path(run_id), data)
        self.assertIn("changed", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(ValueError, "rubric changed after it was presented"):
            rubric.approve(run_id, "s1")
        rubric.present(run_id, "s1")
        approved = rubric.approve(run_id, "s1")
        self.assertEqual(approved["status"], "in_progress")
        self.assertEqual(approved["rubric_approval_hash"],
                         rubric.approval_fingerprint(data, approved["brief_hash"]))
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")

    def test_saved_general_criteria_need_no_repeat_approval(self):
        run = self.prepared_run()
        run_id = run["id"]
        self.assertTrue(rubric.present(run_id, "s1")["approval_needed"])
        self.assertEqual(state.get_run(run_id)["pending_approval"], "rubric")
        state.write_json(rubric.saved_path("code", "Software engineer"),
                         {"criteria": rubric.general_criteria(rubric.load(run_id))})
        code, out, err = self.cli("--session", "s1", "present-rubric", "--run", run_id)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertFalse(shown["approval_needed"])
        record = state.get_run(run_id)
        self.assertEqual((record["status"], record["pending_approval"]), ("in_progress", None))
        self.assertEqual(record["rubric_approval_hash"],
                         rubric.approval_fingerprint(rubric.load(run_id), brief.digest(BRIEF)))
        self.assertIn("step 2", runs.next_step(record))
        brief.plan_path(run_id).write_text(PLAN, encoding="utf-8")
        self.assertRegex(runs.next_step(record), "step 2: present-plan.*confirm-plan")

    def test_unrelated_pause_cannot_be_approved_as_a_rubric_reply(self):
        run = self.prepared_run()
        rubric.present(run["id"], None)
        runs.pause(run["id"], "network down", None)
        with self.assertRaisesRegex(ValueError, "resume the run"):
            rubric.approve(run["id"], None)
        resumed = runs.resume(run["id"], None)
        self.assertEqual(resumed["status"], "paused")
        self.assertEqual(resumed["reason"], state.WAITING_RUBRIC)
        self.assertIn("waiting for the user's reply", runs.next_step(resumed))

    def test_prompt_hook_reminds_only_the_bound_session_and_never_approves(self):
        run = self.prepared_run()
        rubric.present(run["id"], "s1")
        result = json.loads(self.prompt_hook({"session_id": "s1", "prompt": "Looks good"}))
        message = result["additionalContext"]
        self.assertIn(run["id"], message)
        self.assertIn("never as automatic approval", message)
        self.assertIn("normal reply, not a question tool", message)
        self.assertNotIn(BRIEF, message)
        self.assertEqual(result["hookSpecificOutput"]["additionalContext"], message)
        self.assertEqual(self.prompt_hook({"sessionId": "other", "prompt": "Looks good"}), "")
        self.assertEqual(self.prompt_hook({"session_id": "s1", "agent_id": "child"}), "")
        state.update_run(run["id"], lambda r: r.update(sessions="prefix-s1-suffix"))
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")
        state.update_run(run["id"], lambda r: r.update(sessions=["s1"]))
        self.assertIsNone(state.get_run(run["id"])["rubric_approval_hash"])
        rubric.approve(run["id"], "s1")
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")

    def test_prompt_hook_does_not_choose_between_multiple_pending_rubrics(self):
        first, second = self.prepared_run(), self.prepared_run()
        rubric.present(first["id"], "s1")
        rubric.present(second["id"], "s1")
        result = json.loads(self.prompt_hook({"session_id": "s1", "prompt": "LGTM"}))
        self.assertIn("multiple", result["additionalContext"])
        self.assertIn(first["id"], result["additionalContext"])
        self.assertIn(second["id"], result["additionalContext"])
        self.assertIn("Do not assume", result["additionalContext"])
        self.assertIn("normal reply, not a question tool", result["additionalContext"])

    def test_prompt_hook_offers_to_save_plain_chat_feedback_on_a_recently_finished_run(self):
        older, latest = self.prepared_run(), self.prepared_run()

        def finish(run_id, status, days_ago, session="s1"):
            data = state.read_json(state.registry_path(), {"runs": {}})
            data["runs"][run_id].update(status=status, finished_session=session, finished_at=(
                datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds"))
            state.write_json(state.registry_path(), data)

        def note(prompt="next time keep it shorter", session="s1"):
            out = self.prompt_hook({"session_id": session, "prompt": prompt})
            return json.loads(out)["additionalContext"] if out else ""

        finish(older["id"], "fired", 2)
        finish(latest["id"], "retained", 1)
        message = note()
        self.assertIn(f"Stakes run {latest['id']} finished", message)
        self.assertIn("save only after the user agrees", message)
        self.assertIn("not again after the user declines", message)
        self.assertEqual(note(session="other"), "")
        self.assertEqual(note("/stakes list"), "")

        # opening an old run elsewhere doesn't make it "finished in this session"
        finish(latest["id"], "retained", 1, session="elsewhere")
        self.assertIn(older["id"], note())
        finish(older["id"], "fired", 4)
        self.assertEqual(note(), "")
        runs.touch(older["id"], "s1")
        self.assertEqual(note(), "")
        finish(older["id"], "fired", -1)  # a clock that ran ahead
        self.assertEqual(note(), "")

        # an active run in the session silences the note; a pending approval takes priority
        finish(latest["id"], "retained", 0)
        active = self.prepared_run()
        state.update_run(active["id"], lambda r: r.update(status="in_progress"))
        self.assertEqual(note(), "")
        state.update_run(active["id"], lambda r: r.update(status="retained"))
        pending = self.prepared_run()
        rubric.present(pending["id"], "s1")
        message = note()
        self.assertIn(pending["id"], message)
        self.assertNotIn("finished in this session", message)

    def test_an_old_run_paused_without_a_question_does_not_hide_a_later_finish(self):
        paused, finished = self.prepared_run(), self.prepared_run()
        data = state.read_json(state.registry_path(), {"runs": {}})
        data["runs"][paused["id"]].update(status="paused", reason="user paused", updated="2026-01-01T00:00:00+00:00")
        data["runs"][finished["id"]].update(status="retained", finished_session="s1",
                                            finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        state.write_json(state.registry_path(), data)
        message = json.loads(self.prompt_hook({"session_id": "s1", "prompt": "too formal"}))["additionalContext"]
        self.assertIn(f"Stakes run {finished['id']} finished", message)

    def test_plan_requires_presentation_and_changed_plan_cannot_be_confirmed(self):
        run = self.prepared_run()
        run_id = run["id"]
        rubric.present(run_id, "s1")
        rubric.approve(run_id, "s1")
        path = brief.plan_path(run_id)
        path.write_text(PLAN, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "present the plan and wait"):
            brief.confirm_plan(run_id, "s1")
        code, out, err = self.cli("--session", "s1", "present-plan", "--run", run_id)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["commands_note"], brief.COMMAND_SCOPE_NOTE)
        self.assertEqual(shown["paths"]["plan"], str(path))
        self.assertEqual(shown["run"]["reason"], state.WAITING_PLAN)
        self.assertFalse(shown["run"]["commands_approved"])
        path.write_text(PLAN + "\nAdditional detail.\n", encoding="utf-8")
        self.assertIn("changed", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(ValueError, "plan changed after it was presented"):
            brief.confirm_plan(run_id, "s1")
        brief.present_plan(run_id, "s1")
        code, out, err = self.cli("--session", "s1", "confirm-plan", "--run", run_id)
        self.assertEqual(code, 0, err)
        confirmed = json.loads(out)["run"]
        self.assertEqual(confirmed["status"], "in_progress")
        self.assertTrue(confirmed["commands_approved"])
        self.assertEqual(confirmed["plan_hash"], brief.digest(path.read_text(encoding="utf-8")))
        self.assertEqual(confirmed["approved_rubric_hash"], confirmed["rubric_approval_hash"])
        self.assertEqual(confirmed["verification"],
                         {"plan": "run hello.py locally and read its output.", "waived_by_user": None})
        self.assertFalse(Path(run["worktree"]).exists())

    def test_questions_are_visible_resumable_and_bound_to_the_presented_text(self):
        run = self.new_run()
        run_id = run["id"]
        path = runs.question_path(run_id)
        path.write_text("Which greeting? A: hello; B: welcome.", encoding="utf-8")
        code, out, err = self.cli("--session", "s1", "present-question", "--run", run_id)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["paths"]["question"], str(path))
        self.assertEqual(shown["run"]["reason"], state.WAITING_QUESTION)
        self.assertIn("question", json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"])
        self.assertEqual(self.prompt_hook({"session_id": "s2"}), "")
        path.write_text("Which greeting? A: hello; B: goodbye.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "question changed after it was presented"):
            runs.resolve_question(run_id, "s1")
        runs.pause(run_id, "network down", "s1")
        self.assertIn("is paused", json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"])
        self.assertEqual(runs.resume(run_id, "s1")["reason"], state.WAITING_QUESTION)
        runs.present_question(run_id, "s1")
        self.assertEqual(runs.resolve_question(run_id, "s1")["status"], "in_progress")
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")

    def test_hook_does_not_choose_between_different_pending_stages(self):
        first = self.prepared_run()
        second = self.new_run()
        rubric.present(first["id"], "s1")
        runs.question_path(second["id"]).write_text("Choose an option.", encoding="utf-8")
        runs.present_question(second["id"], "s1")
        message = json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"]
        self.assertIn(f"{first['id']} (rubric)", message)
        self.assertIn(f"{second['id']} (question)", message)
        self.assertIn("Do not assume", message)

    def test_user_can_supersede_a_pending_rubric_to_change_the_brief(self):
        run = self.prepared_run()
        run_id = run["id"]
        rubric.present(run_id, "s1")
        runs.question_path(run_id).write_text("Shorter limit?", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "rubric is awaiting"):
            runs.present_question(run_id, "s1")
        runs.dismiss_pending(run_id, "s1")
        with self.assertRaisesRegex(ValueError, "present the rubric and wait"):
            rubric.approve(run_id, "s1")
        changed = BRIEF.replace("Under 30 lines", "Under 25 lines")
        brief.brief_path(run_id).write_text(changed, encoding="utf-8")
        rubric.present(run_id, "s1")
        self.assertEqual(state.get_run(run_id)["reason"], state.WAITING_RUBRIC)
        self.assertEqual(rubric.approve(run_id, "s1")["brief_hash"], brief.digest(changed))

    def test_rubric_can_be_revised_until_the_plan_is_approved_then_both_are_fixed(self):
        run = self.prepared_run()
        run_id = run["id"]
        self.approve_rubric(run_id)
        brief.plan_path(run_id).write_text(PLAN, encoding="utf-8")
        brief.present_plan(run_id, None)
        # the user's reply to the plan needs a general criterion the approved rubric doesn't allow
        runs.dismiss_pending(run_id, None)
        state.write_json(rubric.rubric_path(run_id), {"work_type": "code", "criteria": [
            criterion("acs", ac=["AC-1", "AC-2"]), criterion("images")]})
        revised_plan = PLAN + "\nLink the local images.\n"
        brief.plan_path(run_id).write_text(revised_plan, encoding="utf-8")
        code, out, err = self.cli("present-rubric", "--run", run_id, "--with-plan")
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertTrue(shown["approval_needed"])
        self.assertEqual(shown["commands_note"], brief.COMMAND_SCOPE_NOTE)
        self.assertIn("rubric and plan, shown together", runs.next_step(state.get_run(run_id)))
        brief.plan_path(run_id).write_text(revised_plan + "More.\n", encoding="utf-8")
        self.assertIn("changed", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(ValueError, "plan changed after it was presented"):
            rubric.approve(run_id, None)
        brief.plan_path(run_id).write_text(revised_plan, encoding="utf-8")
        self.assertEqual(rubric.approve(run_id, None)["reason"], state.WAITING_PLAN)
        brief.confirm_plan(run_id, None)
        self.assertIn("step 3", runs.next_step(state.get_run(run_id)))
        for step in (rubric.present, rubric.approve, brief.present_plan, brief.confirm_plan):
            with self.assertRaisesRegex(ValueError, "rubric and plan are fixed"):
                step(run_id, None)
        data = rubric.load(run_id)
        data["criteria"][1]["weight"] = 3
        state.write_json(rubric.rubric_path(run_id), data)
        self.assertIn("/stakes restart", runs.next_step(state.get_run(run_id)))

    def test_a_revised_task_criterion_and_its_plan_are_approved_by_one_reply(self):
        run = self.prepared_run()
        run_id = run["id"]
        state.write_json(rubric.saved_path("code", "Software engineer"),
                         {"criteria": rubric.general_criteria(rubric.load(run_id))})
        self.approve_rubric(run_id)
        brief.plan_path(run_id).write_text(PLAN, encoding="utf-8")
        brief.present_plan(run_id, None)
        runs.dismiss_pending(run_id, None)
        state.write_json(rubric.rubric_path(run_id), {"work_type": "code", "criteria": [
            criterion("acs", weight=2, ac=["AC-1", "AC-2"]), criterion("quality", "H")]})
        with self.assertRaisesRegex(ValueError, "rubric approved before presenting the plan"):
            brief.confirm_plan(run_id, None)
        brief.plan_path(run_id).write_text(PLAN + "\nLink the local images.\n", encoding="utf-8")
        shown = rubric.present(run_id, None, with_plan=True)
        self.assertFalse(shown["approval_needed"])
        self.assertEqual(shown["reason"], state.WAITING_PLAN)
        self.assertTrue(brief.confirm_plan(run_id, None)["commands_approved"])

    def test_restart_needs_the_plan_approved_and_the_run_paused_and_supersedes_it(self):
        run = self.prepared_run()
        run_id = run["id"]
        with self.assertRaisesRegex(runs.StakesError, "change the rubric or plan in the run itself"):
            runs.restart(run_id, None)
        self.approve_rubric(run_id)
        self.approve_plan(run_id)
        with self.assertRaisesRegex(runs.StakesError, "finished run, or a paused run"):
            runs.restart(run_id, None)
        runs.question_path(run_id).write_text("A criterion blocks linking local images.", encoding="utf-8")
        runs.present_question(run_id, "s1")
        runs.pause(run_id, "a criterion blocks linking local images", "s1")
        restarted = runs.restart(run_id, "s1")
        self.assertEqual(restarted["restarted_from"], run_id)
        old = state.get_run(run_id)
        self.assertEqual((old["status"], old["pending_approval"]), ("superseded", None))
        self.assertIn(restarted["id"], old["reason"])
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")
        with self.assertRaisesRegex(runs.StakesError, "cannot resume"):
            runs.resume(run_id, None)

    def test_paused_question_blocks_preflight_and_attempt_checks(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        run_id = run["id"]
        runs.question_path(run_id).write_text("Run the checks?", encoding="utf-8")
        runs.present_question(run_id, "s1")
        with self.assertRaisesRegex(runs.StakesError, "run is paused"):
            scoring.preflight_checks(run_id, "s1")
        runs.resolve_question(run_id, "s1")
        (Path(run["worktree"]) / "work.txt").write_text("work")
        scoring.attempt_done(run_id, "s1", DOER_RECORD)
        runs.present_question(run_id, "s1")
        with self.assertRaisesRegex(runs.StakesError, "run is paused"):
            scoring.run_checks(run_id, "s1")
        with self.assertRaisesRegex(runs.StakesError, "run is paused"):
            scoring.attach_reviews(run_id, PEER_REPORTS, "s1")
        with self.assertRaisesRegex(runs.StakesError, "run is paused"):
            scoring.score(run_id, "s1")


class ReviewedWorkflowTest(PluginTest):
    def test_approval_order_and_deferred_worktree(self):
        run = self.new_run()
        path = Path(run["worktree"])
        self.write_contract(run["id"], [criterion("acs", ac=["AC-1", "AC-2"])])
        brief.plan_path(run["id"]).write_text(PLAN, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "present the rubric"):
            brief.present_plan(run["id"], None)
        # a rubric without general criteria always needs approval, even with nothing (or something) saved
        self.assertTrue(rubric.present(run["id"], None)["approval_needed"])
        state.write_json(rubric.saved_path("code", "Software engineer"), {"criteria": [criterion("tests")]})
        self.assertTrue(rubric.present(run["id"], None)["approval_needed"])
        self.assertEqual(state.get_run(run["id"])["pending_approval"], "rubric")
        rubric.approve(run["id"], None)
        brief.present_plan(run["id"], None)
        brief.confirm_plan(run["id"], None)
        self.assertFalse(path.exists())
        with self.assertRaisesRegex(ValueError, "preflight-checks"):
            rubric.lock(run["id"], None)
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        self.assertTrue(path.exists())
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=path), run["base"])

    def test_check_edit_after_approval_needs_only_a_new_preflight_but_a_weight_change_needs_approval(self):
        run = self.new_run()
        self.write_contract(run["id"], [criterion("tests", weight=3, check=FAIL),
                                        criterion("acs", ac=["AC-1", "AC-2"])])
        self.approve_rubric(run["id"])
        self.approve_plan(run["id"])
        self.repo.joinpath("uncommitted.txt").write_text("keep")

        code, output, error = self.cli("preflight-checks", "--run", run["id"])
        self.assertEqual(code, 0, error)
        self.assertEqual([c["passed"] for c in json.loads(output)["checks"]], [False, True])
        self.assertEqual((self.repo / "uncommitted.txt").read_text(), "keep")
        record = state.get_run(run["id"])
        self.assertIsNone(record["rubric_hash"])
        self.assertEqual((record["attempt"], record["pending"]), (0, None))

        path = rubric.rubric_path(run["id"])
        data = rubric.load(run["id"])
        data["criteria"][0]["check"] = PASS
        state.write_json(path, data)
        brief.verify_plan(state.get_run(run["id"]))  # approvals still hold
        with self.assertRaisesRegex(ValueError, "preflight-checks"):
            rubric.lock(run["id"], None)

        data["criteria"][0]["weight"] = 2
        state.write_json(path, data)
        with self.assertRaisesRegex(ValueError, "rubric's criteria changed after approval"):
            scoring.preflight_checks(run["id"], None)
        data["criteria"][0]["weight"] = 3
        state.write_json(path, data)
        scoring.preflight_checks(run["id"], None)
        self.assertTrue(rubric.lock(run["id"], None)["rubric_hash"])

    def test_findings_block_only_with_material_evidence_and_goal(self):
        criteria = [criterion("acs", ac=["AC-1", "AC-2"]), criterion("quality", "H")]
        checks = [{"id": "acs", "passed": True}]
        concrete = {"kind": "concrete", "severity": 6, "goal": "AC-1", "text": "Missing output",
                    "proof": "hello.py:1 omits output", "impact": "Users cannot see the greeting"}
        advisory = [
            {**concrete, "kind": "disputed"},
            {**concrete, "kind": "subjective"},
            {**concrete, "kind": "nit"},
            {**concrete, "severity": 2},
            {**concrete, "proof": ""},
            {**concrete, "impact": ""},
            {**concrete, "goal": "AC-99"},
        ]
        verdict = {"summary": "Review complete.", "reviewed_criteria": ["acs", "quality"],
                   "advisory_scores": {"quality": {"score": 1, "reason": "A subjective concern"}},
                   "tampering": [], "gaming": []}
        result = scoring.evaluate_reviewed({"criteria": criteria}, checks, {**verdict, "findings": advisory}, BRIEF)
        self.assertTrue(result["retained"])
        self.assertEqual(result["unassessed"], ["quality"])
        self.assertEqual(result["advisory_scores"]["quality"]["score"], 1)
        self.assertFalse(any(f["blocking"] for f in result["findings"]))
        result = scoring.evaluate_reviewed({"criteria": criteria}, checks, {**verdict, "findings": [concrete]}, BRIEF)
        self.assertFalse(result["retained"])
        self.assertTrue(result["findings"][0]["blocking"])
        self.assertLess(result["reward"], 1)
        result = scoring.evaluate_reviewed({"criteria": criteria}, checks,
                                           {**verdict, "findings": [{**concrete, "severity": 3}]}, BRIEF)
        self.assertFalse(result["retained"])
        with self.assertRaisesRegex(ValueError, "findings array"):
            scoring.evaluate_reviewed({"criteria": criteria}, checks, verdict, BRIEF)
        with self.assertRaisesRegex(ValueError, "every rubric criterion"):
            scoring.evaluate_reviewed({"criteria": criteria}, checks,
                                      {**verdict, "reviewed_criteria": ["acs"], "findings": []}, BRIEF)
        with self.assertRaisesRegex(ValueError, "advisory scores"):
            scoring.evaluate_reviewed({"criteria": criteria}, checks,
                                      {**verdict, "advisory_scores": {}, "findings": []}, BRIEF)

    def test_metric_quality_score_gates_retention_with_a_floor(self):
        criteria = [criterion("acs", ac=["AC-1", "AC-2"]), criterion("coverage", "M", 3),
                    criterion("complexity", "M", 1), criterion("design", "H")]
        verdict = {"summary": "Review complete.", "reviewed_criteria": [c["id"] for c in criteria],
                   "advisory_scores": {"design": {"score": 6, "reason": "Fits"}}, "findings": [],
                   "tampering": [], "gaming": []}

        def result(coverage, complexity, coverage_passed=True):
            checks = [{"id": "acs", "passed": True}, {"id": "coverage", "passed": coverage_passed, "value": coverage},
                      {"id": "complexity", "passed": True, "value": complexity, "score": 7}]
            return scoring.evaluate_reviewed({"criteria": criteria}, checks, verdict, BRIEF)

        good = result(10, 10)
        self.assertTrue(good["retained"])
        self.assertEqual((good["quality_score"], good["metric_share"]), (7.0, 0.8))
        self.assertEqual(result(8, 6)["quality_score"], 5.25)
        self.assertTrue(result(8, 6)["retained"])
        self.assertFalse(result(6, 10)["retained"])  # 4.9 is below the bar
        low = result(10, 2)  # weighted 5.6, but one metric is under the floor
        self.assertFalse(low["retained"])
        self.assertEqual(low["quality_below_floor"], ["complexity"])
        self.assertEqual(result(10, 2.9)["quality_below_floor"], [])
        self.assertFalse(result(10, 10, coverage_passed=False)["retained"])  # a metric that could not run fails
        self.assertFalse(result("10", 10)["retained"])  # and only a number counts

    def test_metric_checks_print_their_value_and_the_runner_scores_it(self):
        measured = criterion("coverage", "M", check=python_command("print('3 of 4 lines'); print(85)"),
                             points={"0": 40, "4": 75, "7": 90}, ac=["AC-1"])
        silent = criterion("silent", "M", check=python_command("print('no number here')"), ac=["AC-2"])
        run = self.ready_run([measured, silent])
        (Path(run["worktree"]) / "work.txt").write_text("x", encoding="utf-8")
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        checks = {c["id"]: c for c in scoring.run_checks(run["id"], None)["checks"]}
        self.assertEqual((checks["coverage"]["value"], checks["coverage"]["score"]), (85.0, 6.0))
        self.assertFalse(checks["silent"]["passed"])
        stored = state.read_json(scoring.packet_dir(run["id"], 1) / "checks.json", [])
        self.assertIn("last output line", next(c for c in stored if c["id"] == "silent")["error"])

    def test_review_is_required_and_one_correction_is_allowed(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"]), criterion("quality", "H")])
        (Path(run["worktree"]) / "work.txt").write_text("first", encoding="utf-8")
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        scoring.run_checks(run["id"], None)
        with self.assertRaisesRegex(runs.StakesError, "evaluator has not written"):
            scoring.score(run["id"], None)
        finding = {"kind": "concrete", "severity": 5, "goal": "AC-1", "text": "Missing output",
                   "proof": "work.txt contains first", "impact": "Does not deliver the greeting"}
        verdict = {"attempt": 1, "summary": "Missing output.", "reviewed_criteria": ["acs", "quality"],
                   "advisory_scores": {"quality": {"score": 2, "reason": "Missing output"}},
                   "findings": [finding], "verification": verification(), "tampering": [], "gaming": []}
        state.write_json(scoring.packet_dir(run["id"], 1) / scoring.VERDICT, verdict)
        with self.assertRaisesRegex(runs.StakesError, "specialist reports are missing"):
            scoring.score(run["id"], None)
        with self.assertRaisesRegex(runs.StakesError, "already reviewed"):
            scoring.attach_reviews(run["id"], PEER_REPORTS, None)
        (scoring.packet_dir(run["id"], 1) / scoring.VERDICT).unlink()
        with self.assertRaisesRegex(ValueError, "specialist reports"):
            scoring.attach_reviews(run["id"], {"quality": "No findings."}, None)
        scoring.attach_reviews(run["id"], PEER_REPORTS, None)
        state.write_json(scoring.packet_dir(run["id"], 1) / scoring.VERDICT, verdict)
        self.assertEqual(scoring.score(run["id"], None)["decision"], "continue")
        result = self.attempt(run["id"], {"findings": [
            {"kind": "subjective", "severity": 5, "text": "Alternative design"}]}, change="corrected")
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["attempt"], 2)
        self.assertEqual(result["unassessed"], ["quality"])
        self.assertFalse(result["findings"][0]["blocking"])

    def test_plan_cannot_excuse_itself_from_evidence_and_verification(self):
        run = self.new_run()
        self.write_contract(run["id"], [criterion("acs", ac=["AC-1", "AC-2"])])
        self.approve_rubric(run["id"])
        e2e = "- End-to-end verification: run hello.py locally and read its output."
        current = "- Current behavior: hello.py does not exist yet; confirmed from the repository tree."
        for old, new, error in ((e2e, "- End-to-end verification: Not feasible: no environment", "only the user"),
                                (e2e, "- End-to-end verification: Waived by user:", "user's own words"),
                                (e2e, "", "End-to-end verification"),
                                (current, "- Current behavior: N/A", "Current behavior")):
            with self.subTest(new=new):
                brief.plan_path(run["id"]).write_text(PLAN.replace(old, new), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, error):
                    brief.present_plan(run["id"], None)
        words = '"skip the testing, it is a one-line fix"'
        self.assertEqual(self.approve_plan(run["id"], PLAN.replace(
            e2e, f"- End-to-end verification: Waived by user: {words}"))["verification"],
            {"plan": None, "waived_by_user": words})
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        result = self.attempt(run["id"], {})
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["verification"], {"waived_by_user": words})

    def test_plan_needs_every_section_the_user_reads(self):
        self.assertEqual(brief.plan_errors(PLAN), [])
        for heading in ("## Summary", "## Risks and Changes Ahead", "## Decisions Made for You",
                        "## Detailed Plan", "## Commands", "## Independent Review"):
            with self.subTest(heading=heading):
                errors = "\n".join(brief.plan_errors(PLAN.replace(heading, "## Notes")))
                self.assertIn(f"nonempty {heading}".lower(), errors.lower())
        empty = PLAN.replace("- python hello.py\n", "")
        self.assertIn("nonempty ## Commands", "\n".join(brief.plan_errors(empty)))

    def test_resuming_a_draft_waiting_on_review_does_not_present_it_for_approval(self):
        run_id = self.new_run()["id"]
        self.write_contract(run_id, [criterion("acs", ac=["AC-1", "AC-2"])])
        self.approve_rubric(run_id)
        path = brief.plan_path(run_id)
        path.write_text(PLAN.replace("The reviewer checked the whole plan; no unresolved findings.",
                                     "Pending."), encoding="utf-8")
        self.assertIn("have the doer finish", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(ValueError, "complete ## Independent Review"):
            brief.present_plan(run_id, None)
        self.assertIsNone(state.get_run(run_id)["pending_approval"])
        self.assertTrue(self.approve_plan(run_id)["commands_approved"])

    def test_evaluators_own_verification_decides_retention_not_the_doers_word(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        with self.assertRaisesRegex(runs.StakesError, "--verification"):
            scoring.attempt_done(run["id"], None)
        result = self.attempt(run["id"], {}, verified=False)
        self.assertEqual(result["decision"], "continue")
        self.assertEqual(result["verification"]["outcome"], "failed")

        (Path(run["worktree"]) / "work.txt").write_text("second")
        n = scoring.attempt_done(run["id"], None, DOER_RECORD)["attempt"]
        packet = scoring.packet_dir(run["id"], n)
        self.assertEqual((packet / scoring.DOER_VERIFICATION).read_text(encoding="utf-8").strip(), DOER_RECORD)
        scoring.run_checks(run["id"], None)
        scoring.attach_reviews(run["id"], PEER_REPORTS, None)
        self.assertIn("its own subagents", runs.next_step(state.get_run(run["id"])))
        verdict = {"attempt": n, "summary": "Reviewed.", "reviewed_criteria": ["acs"], "advisory_scores": {},
                   "findings": [], "tampering": [], "gaming": []}
        for report, error in ((None, "verification is missing"),
                              (verification(outcome="blocked"), "could not use the result"),
                              ({**verification(), "outcome": "failed"}, "contradicts")):
            with self.subTest(error=error):
                state.write_json(packet / scoring.VERDICT, {**verdict, "verification": report} if report else verdict)
                with self.assertRaisesRegex((runs.StakesError, ValueError), error):
                    scoring.score(run["id"], None)
        state.write_json(packet / scoring.VERDICT, {**verdict, "verification": verification(passed=False)})
        with self.assertRaisesRegex(runs.StakesError, "fix it in the next attempt"):
            scoring.present_waiver(run["id"], "skip it", None)
        state.write_json(packet / scoring.VERDICT, {**verdict, "verification": verification()})
        result = scoring.score(run["id"], None)
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["verification"]["outcome"], "passed")

    def test_user_can_waive_a_blocked_verification_only_by_confirming_it(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        run_id = run["id"]
        n = self.snapshot(run_id, "work")
        packet = scoring.packet_dir(run_id, n)
        state.write_json(packet / scoring.VERDICT, {"attempt": n, "summary": "Reviewed.", "reviewed_criteria": ["acs"],
                                                    "advisory_scores": {}, "findings": [],
                                                    "tampering": [], "gaming": [],
                                                    "verification": verification(outcome="blocked")})
        self.assertIn("retry within the approved plan", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(runs.StakesError, "could not use the result"):
            scoring.score(run_id, None)
        with self.assertRaisesRegex(ValueError, "present-waiver"):
            scoring.waive_verification(run_id, None)
        code, _, error = self.cli("present-waiver", "--run", run_id, "--user-words", " ")
        self.assertNotEqual(code, 0)
        self.assertIn("own words", error)
        code, out, error = self.cli("present-waiver", "--run", run_id, "--user-words", "I'll test it myself")
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(out)["run"]["reason"], state.WAITING_WAIVER)
        self.assertIn("waiting for the user's reply to the waiver", runs.next_step(state.get_run(run_id)))
        code, _, error = self.cli("waive-verification", "--run", run_id)
        self.assertEqual(code, 0, error)
        result = scoring.score(run_id, None)
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["verification"], {"waived_by_user": "I'll test it myself"})

    def test_restart_preserves_history_and_task_lessons_at_original_base(self):
        run = self.new_run(work_type="document", profile="Travel planner")
        with self.assertRaisesRegex(runs.StakesError, "finished run"):
            runs.restart(run["id"], None)
        task_memory = memory.context_file("task", run)
        memory.add("Respect the user's preference", "human", None, path=task_memory)
        state.update_run(run["id"], lambda r: r.update(status="fired"))
        (self.repo / "later.txt").write_text("later", encoding="utf-8")
        self.git("add", "later.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "later")
        restarted = runs.restart(run["id"], "s2")
        self.assertNotEqual(run["id"], restarted["id"])
        self.assertEqual(restarted["base"], run["base"])
        self.assertEqual(restarted["restarted_from"], run["id"])
        self.assertEqual((restarted["profile"], restarted["work_type"]), ("Travel planner", "document"))
        self.assertEqual(state.get_run(run["id"])["status"], "fired")
        self.assertIn("Respect the user's preference", memory.show(restarted["repo"], restarted))

    def test_document_work_needs_an_evaluator_but_not_coding_specialists(self):
        run = self.ready_run([criterion("deliverable", "H", ac=["AC-1", "AC-2"])],
                             work_type="document", profile="Travel planner")
        result = self.attempt(run["id"], {"advisory_scores": {"deliverable": {
            "score": None, "reason": "Not enough evidence."}}})
        self.assertEqual(result["decision"], "retained")
        self.assertIsNone(result["code_score"])
        self.assertIsNone(result["advisory_scores"]["deliverable"]["score"])
        self.assertFalse((scoring.packet_dir(run["id"], 1) / "peer-reviews.json").exists())

    def test_profiles_are_reusable_without_collision_or_overwrite(self):
        path = profiles.save("Travel Agent", "# Travel agent\n\nBook appropriate journeys.")
        self.assertEqual(path, profiles.path_for("  travel agent  "))
        self.assertNotEqual(profiles.path_for("A/B"), profiles.path_for("A B"))
        with self.assertRaisesRegex(ValueError, "already exists"):
            profiles.save("travel agent", "replacement")
        self.assertIn("Book appropriate journeys", path.read_text(encoding="utf-8"))

    def test_principal_engineer_profile_ships_until_the_user_saves_their_own(self):
        def show(name):
            code, out, err = self.cli("profile-show", "--name", name)
            self.assertEqual(code, 0, err)
            return json.loads(out)

        shipped = show("principal  SOFTWARE engineer")
        self.assertFalse(shipped["exists"])
        self.assertIn("system design", Path(shipped["builtin"]).read_text(encoding="utf-8").casefold())
        self.assertIsNone(show("Travel agent")["builtin"])
        profiles.save("Principal software engineer", "# Principal software engineer\n\nMy own bar.")
        self.assertIsNone(show("Principal software engineer")["builtin"])


class StateTest(PluginTest):
    def test_lock_is_exclusive_until_released(self):
        path = state.registry_path()
        with state.locked(path):
            with self.assertRaises(TimeoutError):
                with state.locked(path, timeout=0.2):
                    pass
        with state.locked(path, timeout=0.2):
            pass


class BriefTest(unittest.TestCase):
    def test_valid_brief_passes(self):
        self.assertEqual(brief.check(BRIEF), [])

    def test_dropped_ask_vague_criterion_and_open_blocker_are_reported(self):
        text = (BRIEF.replace("-> AC-2", "->")
                .replace('prints "hello". Verify', "is fast and robust. Verify")
                .replace("Answer: hello", ""))
        errors = "\n".join(brief.check(text))
        self.assertIn("R-2 maps to no acceptance criterion", errors)
        self.assertIn("AC-1 uses vague terms", errors)
        self.assertIn("blocking question without an 'Answer:' or a proposed 'Default:'", errors)

    def test_blocking_question_with_a_proposed_default_passes(self):
        self.assertEqual(brief.check(BRIEF.replace("Answer: hello", "Default: hello")), [])


class RubricTest(PluginTest):
    def test_metric_criteria_map_a_measured_value_through_monotonic_points(self):
        def errors(*criteria):
            return "\n".join(rubric.validate({"criteria": list(criteria)}))
        self.assertIn("needs 'points'", errors({**criterion("m", "M"), "points": None}))
        self.assertIn("strictly increase or strictly decrease",
                      errors(criterion("m", "M", points={"0": 10, "4": 30, "7": 20})))
        self.assertIn("only M criteria have 'points'", errors(criterion("a", points={"0": 0, "7": 1})))
        self.assertEqual(errors(criterion("m", "M", points={"0": 30, "4": 15, "7": 5})), "")
        lower_is_better = {"0": 30, "4": 15, "7": 5}
        self.assertEqual([rubric.metric_score(lower_is_better, v) for v in (40, 30, 10, 5, 2)],
                         [0.0, 0.0, 5.5, 7.0, 7.0])
        self.assertEqual(rubric.metric_score({"0": 40, "4": 75, "7": 90}, 80), 5.0)
        self.assertIn("metric_share_warning",
                      rubric.metric_share_note([criterion("m", "M", 3), criterion("h", "H", 2)]))
        self.assertEqual(rubric.metric_share_note([criterion("m", "M", 7), criterion("h", "H", 3),
                                                   criterion("gate", "A", 5)]),
                         {"metric_share": 0.7, "metric_share_target": 0.7})

    def test_rubric_rejects_model_judgment_levels_and_instant_gates(self):
        criteria = [criterion("review", "D", ac=["AC-1"]), criterion("checks", gate="instant")]
        errors = "\n".join(rubric.validate({"criteria": criteria}, ["AC-1"]))
        self.assertIn("level must be one of A, B, H, M", errors)
        self.assertIn("gate must be 'hard'", errors)

    def test_saved_rubrics_are_isolated_by_profile_and_type(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])],
                             profile="UX researcher")
        saved = rubric.save_general(run["id"])
        self.assertEqual(saved, rubric.saved_path("code", "ux researcher"))
        self.assertNotEqual(saved, rubric.saved_path("code", "attorney"))
        self.assertNotEqual(saved, rubric.saved_path("document", "UX researcher"))
        self.assertNotEqual(rubric.saved_path("document", "A/B"), rubric.saved_path("document", "A B"))
        self.assertEqual(json.loads(saved.read_text())["profile"], "UX researcher")

    def test_lock_rejects_invalid_check_syntax_before_freezing_rubric(self):
        run = self.new_run()
        invalid = "if (" if os.name == "nt" else "if then"
        self.write_contract(run["id"], [criterion("tests", weight=3, check=invalid),
                                        criterion("acs", ac=["AC-1", "AC-2"])])
        self.approve_rubric(run["id"])
        self.approve_plan(run["id"])

        with self.assertRaisesRegex(ValueError, "invalid .* syntax"):
            rubric.lock(run["id"], None)
        self.assertIsNone(state.get_run(run["id"])["rubric_hash"])

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell check runner")
    def test_powershell_checks_preserve_native_and_shell_failures(self):
        commands = [
            ("$x = 2; if ($x -ne 2) { exit 1 }", 0),
            (python_command("import sys; sys.exit(7)"), 7),
            ("stakes_missing_command_12345", 1),
            (python_command("import sys; sys.exit(7)") + "; Write-Output 'recovered'", 0),
        ]
        for command, expected in commands:
            with self.subTest(command=command):
                proctree.validate(command)
                exit_code, output = proctree.run(command, str(self.tmp), dict(os.environ), 20)
                self.assertEqual(exit_code, expected, output)

    def test_ac_coverage_is_enforced(self):
        criteria = [criterion("tests", weight=3), criterion("t1", ac=["AC-1"])]
        self.assertEqual(rubric.validate({"criteria": criteria}, ["AC-1", "AC-2"]),
                         ["AC-2 is not scored by any criterion"])

    def test_gate_only_on_code_levels_and_general_criteria_need_sources(self):
        errors = "\n".join(rubric.validate({"criteria": [
            criterion("h", "H", gate="hard"), {**criterion("a"), "sources": [{"url": "http://x"}]}]}))
        self.assertIn("gate must be", errors)
        self.assertIn("needs sources", errors)

    def test_tampering_after_lock_is_detected(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        path = rubric.rubric_path(run["id"])
        data = json.loads(path.read_text())
        data["criteria"][0]["check"] = "exit 0"
        state.write_json(path, data)
        with self.assertRaisesRegex(ValueError, "changed after locking"):
            scoring.attempt_done(run["id"], None, DOER_RECORD)

    def test_saved_rubric_keeps_the_standards_but_not_this_repos_commands(self):
        run = self.ready_run([criterion("tests", weight=3, timeout=60), criterion("acs", ac=["AC-1", "AC-2"])])
        saved = json.loads(rubric.save_general(run["id"]).read_text(encoding="utf-8"))["criteria"]
        self.assertEqual([c["id"] for c in saved], ["tests"])
        self.assertFalse({"check", "timeout"} & set(saved[0]))
        self.assertEqual(saved[0]["sources"], SOURCE)

    def test_shipped_rubrics_are_valid_and_cover_the_pip_criteria(self):
        pip_ids = {"big-picture", "blind-spots", "engineering-debt", "independent-quality",
                   "regression-or-vulnerability", "repeat-pr-risk", "reuse", "simplicity"}
        files = sorted(rubric.BUILTIN_DIR.glob("*.json"))
        self.assertTrue(files)
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(path.name):
                shipped = rubric.builtin(data["work_type"], data["profile"].upper())
                self.assertEqual(rubric.general_errors(shipped), [])
                self.assertFalse(any(c.get("check") or c.get("ac") for c in shipped["criteria"]))
                if shipped["work_type"] == "code":
                    self.assertLessEqual(pip_ids, {c["id"] for c in shipped["criteria"]})

    def test_saved_rubric_offers_a_shipped_rubric_until_the_user_saves_one(self):
        def lookup(profile):
            code, out, err = self.cli("saved-rubric", "--work-type", "code", "--profile", profile)
            self.assertEqual(code, 0, err)
            return json.loads(out)

        shipped = lookup("security  ENGINEER")["builtin"]
        self.assertEqual(shipped["profile"], "Security engineer")
        principal = rubric.builtin("code", "Principal software engineer")["criteria"]
        self.assertEqual(shipped["criteria"][:len(principal)], principal)
        self.assertIn("threat-model", {c["id"] for c in shipped["criteria"]})
        self.assertIsNone(lookup("UX researcher")["builtin"])
        state.write_json(rubric.saved_path("code", "Security engineer"), {"criteria": principal})
        self.assertIsNone(lookup("Security engineer")["builtin"])


class TamperingTest(PluginTest):
    def commit(self, message):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_changes_that_could_pass_checks_without_better_work_are_listed(self):
        tests = self.repo / "tests"
        tests.mkdir()
        (tests / "test_a.py").write_text("def test_a():\n    assert f() == 1\n    assert g() == 2\n\n"
                                         "def test_b():\n    assert True\n")
        (tests / "test_old.py").write_text("def test_old():\n    assert True\n")
        (self.repo / "pytest.ini").write_text("[pytest]\naddopts = -q\n")
        (self.repo / "src.py").write_text("import os\n")
        old = self.commit("base")
        (tests / "test_old.py").unlink()
        (tests / "test_a.py").write_text("def test_a():\n    pass\n\n@pytest.mark.skip\ndef test_b():\n"
                                         "    assert True\n")
        (self.repo / "pytest.ini").write_text("[pytest]\naddopts = -q --deselect tests/test_a.py\n")
        (self.repo / "src.py").write_text("import os  # noqa: F401\n")
        new = self.commit("change")

        items = tampering.find(str(self.repo), old, new)
        found = {(i["kind"], i["file"]) for i in items}
        self.assertIn(("deleted test file", "tests/test_old.py"), found)
        self.assertIn(("test, lint, coverage or CI configuration changed", "pytest.ini"), found)
        self.assertIn(("assertions removed", "tests/test_a.py"), found)
        self.assertIn(("test skipped", "tests/test_a.py"), found)
        self.assertIn(("check suppressed", "src.py"), found)
        self.assertEqual([i["id"] for i in items], [f"T{n}" for n in range(1, len(items) + 1)])
        self.assertEqual(tampering.find(str(self.repo), old, old), [])

    def test_changed_repository_file_referenced_by_a_rubric_check_is_listed(self):
        check = self.repo / "tools" / "check_api.py"
        check.parent.mkdir()
        check.write_text("print('before')\n")
        old = self.commit("base")
        check.write_text("print('after')\n")
        new = self.commit("change")

        items = tampering.find(str(self.repo), old, new, ['python "tools/check_api.py"'])
        self.assertIn(("rubric check references a changed repository file", "tools/check_api.py"),
                      {(item["kind"], item["file"]) for item in items})

    def test_packets_list_tampering_and_a_second_attempt_sees_what_changed_since_the_first(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        first = self.attempt(run["id"], {"findings": [BLOCKING]}, change="first")
        self.assertEqual(first["decision"], "continue")
        packet1 = scoring.packet_dir(run["id"], 1)
        self.assertEqual(state.read_json(packet1 / scoring.TAMPERING), [])
        self.assertFalse((packet1 / "since-previous.patch").exists())

        n = self.snapshot(run["id"], "x = 1  # noqa\n", name="work.py")
        packet = scoring.packet_dir(run["id"], n)
        items = state.read_json(packet / scoring.TAMPERING)
        self.assertEqual([(i["id"], i["kind"], i["file"]) for i in items], [("T1", "check suppressed", "work.py")])
        since = (packet / "since-previous.patch").read_text(encoding="utf-8")
        self.assertIn("work.py", since)
        self.assertNotIn("work.txt", since)
        self.assertEqual(state.read_json(packet / "previous-checks.json"), [{"id": "acs", "passed": True}])

        with self.assertRaisesRegex(ValueError, "every tampering.json item exactly once: T1"):
            self.judge(run["id"], n, {"tampering": []})
        with self.assertRaisesRegex(ValueError, "gaming array"):
            self.judge(run["id"], n, {"gaming": None})
        result = self.judge(run["id"], n, {})
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["tampering"][0]["ruling"], "justified")

    def test_a_gaming_ruling_fails_the_attempt(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        n = self.snapshot(run["id"], "x = 1  # noqa\n", name="work.py")
        result = self.judge(run["id"], n, {"tampering": [
            {"id": "T1", "ruling": "gaming", "reason": "Hides a lint failure the rubric measures."}]})
        self.assertFalse(result["retained"])
        self.assertEqual(result["decision"], "continue")
        self.assertEqual(result["gaming"][0]["tampering"], "T1")

    def test_reported_gaming_fails_the_attempt_even_without_tampering_items(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        gaming = [{"text": "Output hard-coded for the check's input", "evidence": "work.txt:1"}]
        result = self.attempt(run["id"], {"gaming": gaming})
        self.assertFalse(result["retained"])
        self.assertEqual((result["decision"], result["gaming"]), ("continue", gaming))
        self.assertLess(scoring.rank(result), scoring.rank({**result, "gaming": []}))


class AttemptLoopTest(PluginTest):
    def test_snapshot_preserves_grouped_commits_and_scores_the_combined_work(self):
        run = self.ready_run([criterion("tests", ac=["AC-1", "AC-2"])])
        worktree = Path(run["worktree"])
        (worktree / "first.txt").write_text("first group")
        self.git("add", "first.txt", cwd=worktree)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "first group", cwd=worktree)

        n = self.snapshot(run["id"], "second group", name="second.txt")
        commits = self.git("log", "--reverse", "--format=%s", f"{run['base']}..HEAD", cwd=worktree).splitlines()
        self.assertEqual(commits, ["first group", f"stakes {run['id']}: attempt 1"])
        diff = (scoring.packet_dir(run["id"], n) / "diff.patch").read_text(encoding="utf-8")
        self.assertIn("first.txt", diff)
        self.assertIn("second.txt", diff)
        self.assertEqual(self.judge(run["id"], n, {})["decision"], "retained")

    def test_run_requires_a_reviewed_approved_plan_and_freezes_it(self):
        run = self.new_run(profile="UX researcher")
        self.assertEqual((run["profile"], run["max_attempts"]), ("UX researcher", 2))
        self.write_contract(run["id"], [criterion("acs", ac=["AC-1", "AC-2"])])
        self.approve_rubric(run["id"])
        with self.assertRaises((ValueError, FileNotFoundError)):
            scoring.preflight_checks(run["id"], None)
        runs.ensure_worktree(run)
        (Path(run["worktree"]) / "work.txt").write_text("premature implementation")
        path = brief.plan_path(run["id"])
        path.write_text(PLAN, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "before plan approval"):
            brief.present_plan(run["id"], None)
        (Path(run["worktree"]) / "work.txt").unlink()
        for text, error in ((PLAN.replace("## Independent Review", "## Notes"), "(?i)Independent Review"),
                            (PLAN.replace("- Beyond the request: None\n", ""), "Beyond the request"),
                            (PLAN.replace("- Not delivered: None\n", ""), "Not delivered"),
                            (PLAN.replace("- Beyond the request: None\n- Not delivered: None\n",
                                          "We note Beyond the request: None and Not delivered: None in prose.\n"),
                             "Beyond the request.*Not delivered"),
                            (PLAN.replace("- Not delivered: None", "- Not delivered:"), "Not delivered")):
            with self.subTest(error=error):
                path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, error):
                    brief.present_plan(run["id"], None)
        self.approve_plan(run["id"])
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        path.write_text(PLAN + "\nChanged approach.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "plan"):
            scoring.attempt_done(run["id"], None, DOER_RECORD)
        path.write_text(PLAN, encoding="utf-8")
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        path.write_text(PLAN + "\nChanged approach.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "another cycle"):
            brief.present_plan(run["id"], None)
        with self.assertRaisesRegex(ValueError, "another cycle"):
            brief.confirm_plan(run["id"], None)
        with self.assertRaisesRegex(ValueError, "plan"):
            scoring.run_checks(run["id"], None)

    def test_worse_attempt_is_reset_to_best_and_second_miss_is_fired(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        first = self.attempt(run["id"], {"findings": [BLOCKING]}, "first")
        self.assertEqual(first["decision"], "continue")
        second = self.attempt(run["id"], {"findings": [{**BLOCKING, "severity": 6}]}, "second")
        self.assertEqual((second["decision"], second["best_attempt"]), ("fired", 1))
        worktree = Path(state.get_run(run["id"])["worktree"])
        self.assertEqual((worktree / "work.txt").read_text(), "first")
        self.assertEqual(state.get_run(run["id"])["status"], "fired")
        self.assertIn(f"stakes/{run['id']}/attempt-2", self.git("tag", "--list", cwd=worktree))
        with self.assertRaises(runs.StakesError):
            scoring.attempt_done(run["id"], None, DOER_RECORD)

    def test_good_attempt_stops_early(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        self.assertEqual(self.attempt(run["id"], {})["decision"], "retained")
        record = state.get_run(run["id"])
        self.assertEqual(record["status"], "retained")
        self.assertIsNotNone(record["finished_at"])
        self.assertIn("finished_session", record)

    def test_packet_holds_only_the_evidence(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        packet = Path(scoring.attempt_done(run["id"], None, DOER_RECORD)["packet"])
        self.assertEqual(sorted(p.name for p in packet.iterdir()),
                         ["brief.md", "diff.patch", scoring.DOER_VERIFICATION, "files.txt", "meta.json",
                          "rubric.json", scoring.TAMPERING])
        with self.assertRaises(runs.StakesError):
            scoring.score(run["id"], None)  # no checks and no verdict yet

    def test_contract_and_worktree_are_frozen_once_an_attempt_is_snapshotted(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        path = brief.brief_path(run["id"])
        path.write_text(BRIEF.replace("A hello script.", "A goodbye script."), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "rubric and plan are fixed"):
            rubric.present(run["id"], None)
        path.write_text(BRIEF, encoding="utf-8")
        with self.assertRaises(ValueError):
            rubric.lock(run["id"], None)
        (Path(run["worktree"]) / "a.txt").write_text("edited after the snapshot")
        with self.assertRaises(runs.StakesError):
            scoring.run_checks(run["id"], None)

    def test_check_side_effects_are_undone_and_a_timeout_kills_the_whole_process_tree(self):
        writes = python_command("open('artifact.txt', 'w').write('x')")
        hangs = python_command("import subprocess, sys; "
                               "subprocess.run([sys.executable, '-c', 'import time; time.sleep(60)'])")
        run = self.ready_run([criterion("tests", weight=3, check=writes),
                              criterion("acs", ac=["AC-1", "AC-2"], check=hangs, timeout=1)])
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        started = time.monotonic()
        result = scoring.run_checks(run["id"], None)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(result["timed_out"], ["acs"])
        self.assertFalse((Path(run["worktree"]) / "artifact.txt").exists())

    def test_work_changed_after_the_verification_record_is_not_counted_as_an_attempt(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        work = Path(run["worktree"]) / "work.txt"
        work.write_text("half done")
        record = self.tmp / "verification.md"
        record.write_text(DOER_RECORD, encoding="utf-8")
        os.utime(record, (work.stat().st_mtime - 60,) * 2)
        code, out, err = self.cli("attempt-done", "--run", run["id"], "--verification", str(record))
        self.assertEqual(code, 1)
        self.assertIn("not counted", err)
        self.assertIn("work.txt", err)
        self.assertEqual((state.get_run(run["id"])["attempt"], state.get_run(run["id"])["pending"]), (0, None))
        tracked = Path(run["worktree"]) / "a.txt"
        tracked.write_text("edited")
        os.utime(record, (work.stat().st_mtime + 5,) * 2)
        os.utime(tracked, (work.stat().st_mtime + 60,) * 2)
        code, _, err = self.cli("attempt-done", "--run", run["id"], "--verification", str(record))
        self.assertEqual(code, 1)
        self.assertIn("a.txt", err)
        for i in range(6):
            (Path(run["worktree"]) / f" spaced {i}.txt").write_text("x")
            os.utime(Path(run["worktree"]) / f" spaced {i}.txt", (work.stat().st_mtime + 60 + i,) * 2)
        code, _, err = self.cli("attempt-done", "--run", run["id"], "--verification", str(record))
        self.assertIn(" spaced 5.txt", err)
        self.assertNotIn("a.txt", err)  # only the five newest are listed
        for i in range(6):
            (Path(run["worktree"]) / f" spaced {i}.txt").unlink()
        os.utime(record, (work.stat().st_mtime + 120,) * 2)
        code, out, err = self.cli("attempt-done", "--run", run["id"], "--verification", str(record))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["attempt"], 1)

    def test_a_check_the_machine_slept_through_runs_again(self):
        runs_file = self.tmp / "check-runs.txt"
        counts = python_command(f"open(r'{runs_file}', 'a').write('x')")
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"], check=counts)])
        runs_file.unlink()
        scoring.attempt_done(run["id"], None, DOER_RECORD)

        class SleptOnce:
            made = 0

            def __enter__(self):
                SleptOnce.made += 1
                self.slept = SleptOnce.made == 1
                return self

            def __exit__(self, *exc):
                return None

        with unittest.mock.patch.object(proctree, "SleepWatch", SleptOnce):
            result = scoring.run_checks(run["id"], None)
        self.assertEqual(runs_file.read_text(), "xx")
        self.assertEqual(result["slept"], [])
        self.assertTrue(result["checks"][0]["passed"])
        checks = state.read_json(scoring.packet_dir(run["id"], 1) / "checks.json", [])
        self.assertEqual(checks[0]["reruns_after_sleep"], 1)

    def test_a_correction_still_carrying_the_previous_record_is_not_counted(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        self.assertEqual(self.attempt(run["id"], {}, verified=False)["decision"], "continue")
        (Path(run["worktree"]) / "work.txt").write_text("corrected")
        previous = (scoring.packet_dir(run["id"], 1) / "meta.json").stat().st_mtime
        os.utime(Path(run["worktree"]) / "work.txt", (previous + 60,) * 2)
        with self.assertRaisesRegex(runs.StakesError, "one from the previous attempt"):
            scoring.attempt_done(run["id"], None, DOER_RECORD, previous - 1)
        with self.assertRaisesRegex(runs.StakesError, "work.txt"):
            scoring.attempt_done(run["id"], None, DOER_RECORD, previous + 0.5)
        self.assertEqual(state.get_run(run["id"])["attempt"], 1)
        state.update_run(run["id"], lambda r: r["verification"].update(waived_by_user="I'll test it"))
        self.assertIn("attempt-done --verification", runs.next_step(state.get_run(run["id"])))

    def test_a_check_still_slept_through_after_its_reruns_blocks_scoring(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])])
        scoring.attempt_done(run["id"], None, DOER_RECORD)

        class AlwaysSlept:
            slept = True

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return None

        with unittest.mock.patch.object(proctree, "SleepWatch", AlwaysSlept):
            self.assertEqual(scoring.run_checks(run["id"], None)["slept"], ["acs"])
        scoring.attach_reviews(run["id"], PEER_REPORTS, None)
        self.assertIn("slept through checks", runs.next_step(state.get_run(run["id"])))
        with self.assertRaisesRegex(runs.StakesError, "slept through some checks"):
            self.judge(run["id"], 1, {})
        scoring.run_checks(run["id"], None)
        self.assertEqual(scoring.slept_checks(run["id"], 1), [])
        self.assertFalse((scoring.packet_dir(run["id"], 1) / scoring.VERDICT).exists())
        self.assertTrue((state.run_dir(run["id"]) / "verdicts" / "attempt-1-before-recheck-1.json").exists())
        self.assertEqual(self.judge(run["id"], 1, {})["decision"], "retained")

    def test_sleep_watch_notices_a_wall_clock_jump_between_ticks(self):
        times = iter([0.0] + [100.0 + i for i in range(100000)])
        with proctree.SleepWatch(clock=lambda: next(times), tick=0.001) as slept:
            time.sleep(0.05)
        self.assertTrue(slept.slept)
        woke_at_end = iter([0.0, 100.0])
        with proctree.SleepWatch(clock=lambda: next(woke_at_end), tick=60) as late:
            pass
        self.assertTrue(late.slept)
        with proctree.SleepWatch(tick=0.01) as awake:
            time.sleep(0.05)
        self.assertFalse(awake.slept)

    def test_protected_rubric_check_files_run_and_are_bound_to_the_lock(self):
        run_id = self.new_run()["id"]
        checks = rubric.checks_dir(run_id)
        if os.name == "nt":
            script = checks / "pass.ps1"
            script.write_text("exit 0\n", encoding="utf-8")
            command = '& "$env:STAKES_CHECKS\\pass.ps1"'
        else:
            script = checks / "pass.sh"
            script.write_text("exit 0\n", encoding="utf-8")
            command = 'sh "$STAKES_CHECKS/pass.sh"'
        self.write_contract(run_id, [criterion("checks", ac=["AC-1", "AC-2"], check=command)])
        self.approve_rubric(run_id)
        self.approve_plan(run_id)
        preflight = scoring.preflight_checks(run_id, None)
        self.assertTrue(preflight["checks"][0]["passed"])
        locked = rubric.lock(run_id, None)
        self.assertTrue(locked["rubric_hash"])

        scoring.attempt_done(run_id, None, DOER_RECORD)
        self.assertTrue(scoring.run_checks(run_id, None)["checks"][0]["passed"])
        script.write_text(script.read_text(encoding="utf-8") + "\n# changed after lock\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "protected check files changed after locking"):
            rubric.verify_locked(state.get_run(run_id))

    def test_a_check_that_rewrites_source_fails_and_later_checks_see_the_snapshot(self):
        formats = python_command("open('a.txt', 'w').write('formatted')")
        sees_format = python_command("import sys; sys.exit(open('a.txt').read() != 'formatted')")
        run = self.ready_run([criterion("tests", weight=3, check=formats),
                              criterion("acs", ac=["AC-1", "AC-2"], check=sees_format)])
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        result = scoring.run_checks(run["id"], None)
        self.assertEqual([c["passed"] for c in result["checks"]], [False, False])
        self.assertEqual(result["changed_source"], ["tests"])
        self.assertEqual((Path(run["worktree"]) / "a.txt").read_text(), "a\n")
        self.assertEqual(self.git("status", "--porcelain", cwd=run["worktree"]), "")

    def test_a_timeout_also_kills_children_whose_parent_already_exited(self):
        marker = self.tmp / "orphan-alive.txt"
        script = self.tmp / "spawn.py"
        script.write_text("import subprocess, sys\n"
                          "subprocess.Popen([sys.executable, '-c', 'import pathlib, sys, time; time.sleep(3); "
                          "pathlib.Path(sys.argv[1]).write_text(\"alive\")', sys.argv[1]])\n")
        patch = contextlib.nullcontext()
        if os.name == "nt":  # a slow job assignment must not let the shell start a child outside the job
            contain = proctree._contain
            patch = unittest.mock.patch.object(proctree, "_contain", lambda p: (time.sleep(1), contain(p))[1])
        with patch:
            prefix = "& " if os.name == "nt" else ""
            proctree.run(f'{prefix}"{sys.executable}" "{script}" "{marker}"', str(self.tmp), dict(os.environ), timeout=1)
        time.sleep(4)
        self.assertFalse(marker.exists())


class GuardTest(PluginTest):
    def decide(self, command=None, session="other", evaluator=False, tool="Bash", cwd=None, parent=None, role=None,
               subagent=None, **args):
        if command is not None:
            args["command"] = command
        role = "evaluator" if evaluator else role
        return guard.decide({"session": session, "parent": parent, "tool": tool, "args": args,
                             "cwd": str(cwd or self.tmp), "evaluator": evaluator, "role": role,
                             "subagent": bool(parent or role) if subagent is None else subagent})

    def test_publishing_is_denied_only_while_a_run_is_active(self):
        run = self.new_run(session="s1")
        self.assertIsNotNone(self.decide("git push origin main", session="s1"))
        self.assertIsNotNone(self.decide(f'git -C "{run["worktree"]}" push'))
        self.assertIsNotNone(self.decide("gh pr create --fill", session="s1"))
        self.assertIsNotNone(self.decide(None, session="s1", tool="github-mcp-server-create_pull_request"))
        self.assertIsNone(self.decide("git stash push -m wip", session="s1"))
        self.assertIsNone(self.decide("git push origin main"))  # another session, unrelated repo
        state.update_run(run["id"], lambda r: r.update(status="retained"))
        self.assertIsNone(self.decide("git push origin main", session="s1"))

    def test_writing_docs_that_mention_git_push_is_allowed(self):
        self.new_run(session="s1")
        self.assertIsNone(self.decide(session="s1", tool="edit", path="README.md", new_str="run git push"))

    def test_evaluator_reads_only_its_pending_packet_and_worktree(self):
        run = self.new_run()
        folder = state.run_dir(run["id"])
        packet = folder / "packets" / "attempt-1"
        worktree = Path(run["worktree"])
        self.assertIsNotNone(self.decide(evaluator=True, tool="view", path=str(packet / "diff.patch")))  # none pending
        state.update_run(run["id"], lambda r: r.update(pending=1))
        self.assertIsNotNone(self.decide(evaluator=True, tool="view", path=str(folder / "private" / "plan.md")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="grep", path=str(folder)))
        self.assertIsNotNone(self.decide(evaluator=True, tool="view", path=str(packet / ".." / ".." / "private")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="view", path=str(state.home() / "memory")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="view", path=str(folder / "packets" / "attempt-2")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="grep", path=str(state.home().parent)))
        self.assertIsNotNone(self.decide(evaluator=True, tool="grep", pattern="journal", cwd=self.repo))
        self.assertIsNone(self.decide(evaluator=True, tool="grep", pattern="def ", cwd=worktree))
        self.assertIsNone(self.decide(evaluator=True, tool="view", path=str(packet / "diff.patch")))
        self.assertIsNone(self.decide(evaluator=True, tool="view", path=str(worktree / "a.txt")))
        self.assertIsNone(self.decide(evaluator=True, tool="create", path=str(packet / "verdict.json")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="create", path=str(packet / "brief.md")))
        # on the allowlist for how its own run is scored, read-only
        scoring_code = guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts" / "scoring.py"
        self.assertIsNone(self.decide(evaluator=True, tool="view", path=str(scoring_code)))
        self.assertIsNone(self.decide(evaluator=True, tool="view", path=str(folder / "checks" / "greet_check.py")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="create", path=str(folder / "checks" / "x.py")))
        self.assertIsNotNone(self.decide(evaluator=True, tool="edit", path=str(scoring_code)))
        self.assertIsNotNone(self.decide("ls", evaluator=True))
        self.assertIsNotNone(self.decide(evaluator=True, tool="github-mcp-server-create_pull_request"))
        spaced = state.home() / "worktrees" / "My Project-abc123"
        state.update_run(run["id"], lambda r: r.update(worktree=str(spaced)))
        self.assertIsNone(self.decide(evaluator=True, tool="view", path=str(spaced / "a.py")))

    def test_only_the_evaluator_writes_the_verdict(self):
        run = self.new_run()
        verdict = state.run_dir(run["id"]) / "packets" / "attempt-1" / "verdict.json"
        self.assertIsNotNone(self.decide(tool="Write", file_path=str(verdict)))
        self.assertIsNotNone(self.decide(f"echo {{}} > {verdict}"))
        self.assertIsNotNone(self.decide(tool="create", path="verdict.json", cwd=verdict.parent))
        self.assertIsNotNone(self.decide("echo {} > verdict.json", cwd=verdict.parent))
        self.assertIsNotNone(self.decide(f'Set-Location "{verdict.parent}"; Set-Content verdict.json "{{}}"',
                                         cwd=self.repo))
        self.assertIsNone(self.decide(tool="edit", path="notes.md", new_str=f"the evaluator writes {verdict}"))

    def test_evaluator_delegates_to_subagents_that_still_cannot_write_its_verdict(self):
        run = self.new_run(session="s1")
        state.update_run(run["id"], lambda r: r.update(pending=1))
        packet = state.run_dir(run["id"]) / "packets" / "attempt-1"
        self.assertIsNone(self.decide(evaluator=True, tool="task", session="e1", parent="s1",
                                      prompt=f'Use packet "{packet}". Run in "{run["worktree"]}".'))
        self.assertIsNotNone(self.decide(evaluator=True, tool="task", session="e1", parent="s1",
                                         prompt=f'Also read "{packet.parent.parent / "private"}".'))
        self.assertIsNone(self.decide("npm start", session="sub", parent="e1", cwd=self.tmp))
        self.assertIsNotNone(self.decide(session="sub", parent="e1", tool="create", path=str(packet / "verdict.json")))

    def test_patch_tool_allows_only_the_evaluators_own_verdict(self):
        run = self.new_run()
        state.update_run(run["id"], lambda r: r.update(pending=1))
        packet = state.run_dir(run["id"]) / "packets" / "attempt-1"
        verdict = packet / "verdict.json"
        patch = f"*** Begin Patch\n*** Add File: {verdict}\n+{{}}\n*** End Patch\n"
        payload = {"sessionId": "s1", "agentType": "stakes:evaluator", "toolName": "apply_patch",
                   "toolArgs": patch, "cwd": str(self.repo)}
        self.assertIsNone(guard.decide(guard.parse(payload)))
        payload["toolArgs"] = json.dumps(patch)
        self.assertIsNone(guard.decide(guard.parse(payload)))
        payload["toolArgs"] = {"command": patch}
        self.assertIsNone(guard.decide(guard.parse(payload)))
        payload["toolName"] = "Edit"
        payload["toolArgs"] = patch
        self.assertIsNone(guard.decide(guard.parse(payload)))
        payload["toolArgs"] = patch.replace("*** End Patch", f"*** Add File: {packet / 'brief.md'}\n+x\n*** End Patch")
        self.assertIsNotNone(guard.decide(guard.parse(payload)))
        payload["toolArgs"] = patch
        payload.pop("agentType")
        self.assertIsNotNone(guard.decide(guard.parse(payload)))

    def test_evaluator_is_confined_to_its_own_run_even_with_relative_paths(self):
        mine, other = self.new_run(session="s1"), self.new_run(session="s2")
        state.update_run(mine["id"], lambda r: r.update(pending=1))
        packet = state.run_dir(mine["id"]) / "packets" / "attempt-1"
        packet.mkdir(parents=True)

        def evaluator(tool, path, cwd=None):
            return self.decide(evaluator=True, session="sub", parent="s1", tool=tool, path=path, cwd=cwd)
        self.assertIsNotNone(evaluator("view", "../../private/journal.md", cwd=packet))
        self.assertIsNone(evaluator("view", "diff.patch", cwd=packet))
        self.assertIsNotNone(evaluator("view", str(state.run_dir(other["id"]) / "packets")))
        self.assertIsNotNone(evaluator("view", other["worktree"]))
        self.assertIsNotNone(evaluator("view", str(state.run_dir(other["id"]) / "checks")))
        self.assertIsNone(evaluator("create", "verdict.json", cwd=packet))
        self.assertIsNotNone(evaluator("create", "../attempt-2/verdict.json", cwd=packet))
        # one session driving two runs that both wait for a verdict: the evaluator gets neither
        third = self.new_run(session="s1")
        state.update_run(third["id"], lambda r: r.update(pending=1))
        self.assertIsNotNone(evaluator("create", "verdict.json", cwd=packet))
        third_verdict = state.run_dir(third["id"]) / "packets" / "attempt-1" / "verdict.json"
        self.assertIsNotNone(evaluator("create", str(third_verdict)))
        runs.pause(third["id"], "waiting on the user", None)  # a paused run is never evaluated
        self.assertIsNone(evaluator("create", "verdict.json", cwd=packet))
        self.assertIsNotNone(evaluator("create", str(third_verdict)))

    def test_parse_names_the_stakes_role_from_either_payload_shape(self):
        for payload, role in (({"agentType": "stakes:doer"}, "doer"), ({"agent_type": "reviewer"}, "reviewer"),
                              ({"agentName": "stakes/evaluator"}, "evaluator"),
                              ({"agent_type": "general-purpose"}, None), ({}, None)):
            with self.subTest(payload=payload):
                self.assertEqual(guard.parse({"toolName": "view", **payload})["role"], role)

    def test_doer_and_reviewer_cannot_read_how_work_is_scored(self):
        self.new_run(session="s1")
        scripts = guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts"
        for role in ("doer", "reviewer"):
            with self.subTest(role=role):
                self.assertIsNotNone(self.decide(role=role, tool="view", path=str(scripts / "scoring.py")))
                self.assertIsNotNone(self.decide(role=role, tool="grep", path=str(guard.PLUGIN_ROOT / "hooks")))
                self.assertIsNotNone(self.decide(role=role, tool="view",
                                                 path=str(guard.PLUGIN_ROOT / "agents" / "evaluator.agent.md")))
                self.assertIsNotNone(self.decide(f'cat "{scripts / "scoring.py"}"', role=role))
                self.assertIsNotNone(self.decide(f'Get-Content {scripts / "rubric.py"}', role=role))
                self.assertIsNone(self.decide(role=role, tool="view",
                                              path=str(guard.PLUGIN_ROOT / "agents" / "doer.agent.md")))
                self.assertIsNone(self.decide(role=role, tool="view", path=str(self.repo / "a.txt")))
        # the same reads are ordinary for the main session
        self.assertIsNone(self.decide(tool="view", path=str(scripts / "scoring.py")))

    def test_doer_and_reviewer_cannot_read_or_change_run_check_files(self):
        run = self.new_run(session="s1")
        checks = rubric.checks_dir(run["id"])
        hidden = checks / "hidden"
        checks_file = checks / "check.py"
        hidden_file = hidden / "calibration.json"
        checks_file.write_text("print('check')\n")
        hidden.mkdir()
        hidden_file.write_text("{}\n")
        for role in ("doer", "reviewer"):
            with self.subTest(role=role):
                self.assertIsNotNone(self.decide(role=role, tool="view", path=str(checks_file)))
                self.assertIsNotNone(self.decide(role=role, tool="view", path=str(hidden_file)))
                self.assertIsNotNone(self.decide(role=role, tool="grep", path=str(checks.parent)))
                self.assertIsNotNone(self.decide(role=role, tool="create", path=str(checks_file)))
                self.assertIsNotNone(self.decide(f'cat "{checks_file}"', role=role))
                self.assertIsNotNone(self.decide(f'echo changed > "{checks_file}"', role=role))

    def test_doer_runs_bundled_metric_scripts_but_cannot_search_above_the_scoring_code(self):
        self.new_run(session="s1")
        scripts = guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts"
        stakes_skill = guard.PLUGIN_ROOT / "skills" / "stakes"
        for command in (f'dotnet test --collect:"XPlat Code Coverage"; python "{scripts}\\code_metrics.py" '
                        "diff-coverage --report c.xml",
                        f'python -m pytest -q --cov | tail -3; python "{scripts}\\code_metrics.py" '
                        "diff-coverage --report coverage.xml",
                        f'grep -n Risks "{stakes_skill}\\reference\\plan.md"'):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, role="doer"))
        self.assertIsNotNone(self.decide(f'python "{scripts}\\code_metrics.py" diff-coverage --report c.xml; '
                                         f'cat "{scripts}\\scoring.py"', role="doer"))
        for role in ("doer", "reviewer"):
            with self.subTest(role=role):
                self.assertIsNotNone(self.decide(f'rg -n QUALITY "{stakes_skill}"', role=role))
                self.assertIsNotNone(self.decide(f"Get-ChildItem -Recurse {guard.PLUGIN_ROOT}", role=role))
                self.assertIsNotNone(self.decide(role=role, tool="grep", pattern="QUALITY", path=str(stakes_skill)))
                self.assertIsNotNone(self.decide(role=role, tool="glob", pattern="**/*.py", cwd=guard.PLUGIN_ROOT))
                self.assertIsNone(self.decide(role=role, tool="grep", pattern="Risks",
                                              path=str(stakes_skill / "reference")))
                self.assertIsNone(self.decide(role=role, tool="grep", pattern="def ", cwd=self.repo))

    def test_doer_runs_only_its_own_stakes_commands_and_launches_only_stakes_agents(self):
        run = self.new_run(session="s1")
        cli = f'python "{guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts" / "stakes_run.py"}"'
        for command in (f"{cli} saved-rubric --work-type code --profile x", f"{cli} show --run {run['id']}",
                        f"{cli} --session s1 memory-show --run {run['id']}", f"{cli} check-plan --run {run['id']}",
                        f"python (Join-Path $s 'stakes_run.py') show --run {run['id']}; "
                        "if (-not $?) { Write-Error 'Could not locate stakes_run.py in expected places' }"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, role="doer"))
        for command in (f"{cli} approve-rubric --run {run['id']}", f"{cli} score --run {run['id']}",
                        f"python (Join-Path $s 'stakes_run.py') confirm-plan --run {run['id']}"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.decide(command, role="doer"))
        self.assertIsNone(self.decide(f"{cli} approve-rubric --run {run['id']}"))  # the router may
        self.assertIsNotNone(self.decide(f'{cli} memory-add --source human --scope project --run {run["id"]} '
                                         '--lesson "Voice: casual"', role="doer"))
        self.assertIsNotNone(self.decide(f"{cli} memory-edit --id abc123 --remove", role="doer"))
        self.assertIsNotNone(self.decide(f"{cli} memory-edit --id abc123 --remove", role="reviewer"))
        self.assertIsNotNone(self.decide(f"{cli} memory-edit --id abc123 --remove", role="general-purpose"))
        self.assertIsNotNone(self.decide(role="doer", tool="task", agent_type="stakes:evaluator", prompt="judge"))
        self.assertIsNotNone(self.decide(role="doer", tool="agent", subagent_type="doer", prompt="part of it"))
        self.assertIsNotNone(self.decide(role="doer", tool="task", agent_type="stakes:rubric-author", prompt="x"))
        self.assertIsNone(self.decide(role="doer", tool="task", agent_type="stakes:reviewer", prompt="review"))
        self.assertIsNone(self.decide(role="doer", tool="task", agent_type="general-purpose", prompt="reproduce it"))

    def test_only_the_router_rubric_author_and_evaluator_are_trusted_with_scoring(self):
        run = self.new_run(session="s1")
        scoring_code = str(guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts" / "scoring.py")
        checks = state.run_dir(run["id"]) / "checks"
        cli = f'python "{guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts" / "stakes_run.py"}"'
        # an ordinary helper is denied by its own calls, whatever its parent's prompt said
        helper = {"role": None, "subagent": True, "parent": "doer-agent"}
        self.assertIsNotNone(self.decide(tool="view", path=scoring_code, **helper))
        self.assertIsNotNone(self.decide(tool="view", path=str(checks / "greet_check.py"), **helper))
        self.assertIsNotNone(self.decide("python $env:STAKES_CHECKS/greet_check.py", **helper))
        self.assertIsNotNone(self.decide(f"{cli} score --run {run['id']}", **helper))
        self.assertIsNotNone(self.decide(tool="create", path=str(state.run_dir(run["id"]) / "rubric.json"), **helper))
        self.assertIsNotNone(self.decide(tool="task", agent_type="stakes:evaluator", prompt="judge", **helper))
        self.assertIsNone(self.decide(tool="view", path=str(Path(run["worktree"]) / "app.py"), **helper))
        # the trusted: the main session (no agent or parent id) and the rubric author, which writes checks
        for trusted in ({"role": None, "subagent": False}, {"role": "rubric-author", "subagent": True}):
            with self.subTest(trusted=trusted):
                self.assertIsNone(self.decide(tool="view", path=scoring_code, **trusted))
                self.assertIsNone(self.decide(tool="create", path=str(checks / "greet_check.py"), **trusted))
        # the payload decides who is a subagent: an agent or parent id, even with no agent type
        self.assertTrue(guard.parse({"toolName": "view", "agentId": "a1"})["subagent"])
        self.assertTrue(guard.parse({"tool_name": "Read", "parent_agent_id": "s1"})["subagent"])
        self.assertFalse(guard.parse({"tool_name": "Read", "agent_type": "stakes:doer"})["subagent"])

    def test_router_only_commands_are_real_cli_commands(self):
        parser_choices = set(next(a for a in stakes_run.build_parser()._actions if a.dest == "cmd").choices)
        self.assertLessEqual(guard.ROUTER_CLI, parser_choices)

    def test_doer_may_run_its_rubric_checks_even_when_they_reach_into_the_scoring_scripts(self):
        run = self.new_run(session="s1")
        scripts = guard.PLUGIN_ROOT / "skills" / "stakes" / "scripts"
        check = f"python -c \"import sys; sys.path.insert(0, r'{scripts}'); import code_metrics\""
        protected = 'python "$env:STAKES_CHECKS/greet_check.py"'
        state.write_json(rubric.rubric_path(run["id"]), {"criteria": [criterion("metric", "M", check=check),
                                                                      criterion("hidden", check=protected)]})
        self.assertIsNone(self.decide(f". ./env.ps1\n{check}", role="doer"))
        self.assertIsNotNone(self.decide(f"{check}; cat \"{scripts / 'scoring.py'}\"", role="doer"))
        # checks that use the protected per-run files run only at scoring
        self.assertIsNotNone(self.decide(protected, role="doer"))

    def test_doer_writes_only_its_worktree_and_private_folder(self):
        run = self.new_run(session="s1")
        folder = state.run_dir(run["id"])
        self.assertIsNone(self.decide(role="doer", tool="create", path=str(folder / "private" / "plan.md")))
        self.assertIsNone(self.decide(role="doer", tool="create", path=str(folder / "handoff" / "review-guide.md")))
        self.assertIsNone(self.decide(role="doer", tool="edit", path=str(Path(run["worktree"]) / "hello.py")))
        self.assertIsNotNone(self.decide(role="doer", tool="edit", path=str(folder / "rubric.json")))
        self.assertIsNotNone(self.decide(role="doer", tool="create", path=str(folder / "brief.md")))
        self.assertIsNotNone(self.decide(role="doer", tool="edit", path=str(state.registry_path())))
        self.assertIsNotNone(self.decide(role="doer", tool="edit",
                                         path=str(guard.PLUGIN_ROOT / "agents" / "doer.agent.md")))
        self.assertIsNotNone(self.decide(f'Set-Content "{folder / "rubric.json"}" "{{}}"', role="doer"))
        self.assertIsNone(self.decide(f'Add-Content "{folder / "private" / "journal.md"}" "note"', role="doer"))
        self.assertIsNone(self.decide(role="reviewer", tool="view", path=str(folder / "private" / "plan.md")))

    def test_doer_writes_the_handoff_of_its_own_finished_run(self):
        run = self.new_run(session="s1")
        guide = state.run_dir(run["id"]) / "handoff" / "review-guide.md"
        state.update_run(run["id"], lambda r: r.update(status="retained"))
        self.assertIsNone(self.decide(role="doer", session="s1", tool="create", path=str(guide)))
        self.assertIsNotNone(self.decide(role="doer", session="other", tool="create", path=str(guide)))
        self.assertIsNotNone(self.decide(role="doer", session="s1", tool="create",
                                         path=str(state.run_dir(run["id"]) / "private" / "plan.md")))

    def test_unbound_run_still_guards_its_checkout_and_the_cli_binds_the_session(self):
        run = self.new_run(session="")
        self.assertEqual(run["sessions"], [])
        self.assertIsNotNone(self.decide("gh pr create --fill", cwd=self.repo))
        self.assertIsNone(self.decide("gh pr create --fill"))  # elsewhere
        command = f'python "{PLUGIN}/skills/stakes/scripts/stakes_run.py" show --run {run["id"]}'
        payload = {"session_id": "s7", "tool_name": "Bash", "tool_input": {"command": command}}
        done = subprocess.run([sys.executable, str(PLUGIN / "hooks" / "guard.py")],
                              input=json.dumps(payload).encode(), capture_output=True)
        self.assertEqual((done.returncode, done.stdout), (0, b""))
        self.assertEqual(state.get_run(run["id"])["sessions"], ["s7"])
        self.assertIsNotNone(self.decide("git push", session="s7"))
        runs.pause(run["id"], "network down", None)
        self.assertIsNone(self.decide("gh pr create --fill", cwd=self.repo))

    def test_hook_entry_point_handles_both_payload_shapes_a_bom_and_garbage(self):
        self.new_run(session="s1")

        def run_hook(raw: bytes):
            done = subprocess.run([sys.executable, str(PLUGIN / "hooks" / "guard.py")], input=raw,
                                  capture_output=True, env={**os.environ})
            self.assertEqual(done.returncode, 0)
            return done.stdout.decode()

        claude = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "git push"}}
        copilot = {"sessionId": "s1", "toolName": "bash", "toolArgs": json.dumps({"command": "git push"})}
        for payload in (claude, copilot):
            out = json.loads(run_hook(b"\xef\xbb\xbf" + json.dumps(payload).encode()))
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        # Shape captured from Copilot CLI 1.0.121: a subagent has its own session id plus its parent's.
        subagent = {"session_id": "sub", "parent_agent_id": "s1", "tool_name": "Bash",
                    "tool_input": {"command": "git push"}}
        self.assertIn("deny", run_hook(json.dumps(subagent).encode()))
        journal = str(state.home() / "runs" / "x" / "private" / "journal.md")
        evaluator = {"session_id": "sub", "agent_type": "stakes:evaluator", "parent_agent_id": "s1",
                     "tool_name": "Read", "tool_input": {"path": journal}}
        self.assertIn("deny", run_hook(json.dumps(evaluator).encode()))
        self.assertEqual(run_hook(b'{"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "ls"}}'), "")
        self.assertIn("deny", run_hook(b"not json but git push"))
        self.assertEqual(run_hook(b"not json"), "")


class MemoryTest(PluginTest):
    def test_check_lessons_persist_without_mislabeling_them_as_evaluator_judgment(self):
        memory.add("Check edge cases", "checks", "github.com/owner/repo")
        memory.add("Keep compatibility", "human", "github.com/owner/repo")
        self.assertEqual([source for source, _, _ in memory.lessons(memory.file_for("github.com/owner/repo"))],
                         ["human", "checks"])
        self.assertIn("[checks] Check edge cases", memory.show("github.com/owner/repo"))

    def test_human_lessons_rank_first_duplicates_are_dropped_and_index_points_to_files(self):
        memory.add("Evaluator lesson", "evaluator", "github.com/owner/repo")
        memory.add("Human lesson", "human", "github.com/owner/repo")
        memory.add("human LESSON", "human", "github.com/owner/repo")
        items = memory.lessons(memory.file_for("github.com/owner/repo"))
        self.assertEqual([t for _, _, t in items], ["Human lesson", "Evaluator lesson"])
        shown = memory.show("github.com/owner/repo")
        self.assertIn("projects/github-com-owner-repo.md (2 lessons, 1 from you)", shown)
        self.assertLess(shown.index("Human lesson"), shown.index("Evaluator lesson"))

    def test_human_confirmation_promotes_an_evaluator_lesson_and_cannot_be_downgraded(self):
        repo = "github.com/owner/repo"
        memory.add("preserve offline support", "evaluator", repo)
        memory.add("Preserve offline support", "human", repo)
        memory.add("preserve offline support", "evaluator", repo)

        self.assertEqual([(source, text) for source, _, text in memory.lessons(memory.file_for(repo))],
                         [("human", "Preserve offline support")])
        shown = memory.show(repo)
        self.assertIn("projects/github-com-owner-repo.md (1 lessons, 1 from you)", shown)
        self.assertIn("[human] Preserve offline support", shown)

    def test_general_human_feedback_is_shown_before_project_evaluator_lessons(self):
        repo = "github.com/owner/repo"
        memory.add("Keep public API behavior stable", "human", None)
        memory.add("Remove the old API", "evaluator", repo)
        shown = memory.show(repo)
        self.assertLess(shown.index("Keep public API behavior stable"), shown.index("Remove the old API"))
        self.assertEqual(memory.show(None).count("Keep public API behavior stable"), 1)

    def test_project_lesson_outside_a_repo_is_an_error(self):
        code, _, err = self.cli("memory-add", "--lesson", "x", "--source", "human", "--scope", "project",
                                "--cwd", str(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn("need a Git repository", err)

    def test_feedback_for_a_run_is_filed_under_its_repository_from_anywhere(self):
        run = self.new_run()
        code, out, err = self.cli("memory-add", "--lesson", "x", "--source", "human", "--scope", "project",
                                  "--run", run["id"], "--cwd", str(self.tmp))
        self.assertEqual(code, 0, err)
        self.assertIn("github-com-owner-repo.md", out)

    def test_a_corrected_lesson_is_changed_or_removed_in_place(self):
        repo = "github.com/owner/repo"
        path = memory.file_for(repo)
        memory.add("Use tabs in YAML", "evaluator", repo)
        memory.add("Keep the public API stable", "human", repo)
        memory.add("Keep docs short", "human", None)
        shown = memory.show(repo, everything=True)
        old_id = memory.lesson_id("Use tabs in YAML")
        self.assertIn(f"[evaluator] Use tabs in YAML  (lesson {old_id})", shown)
        self.assertNotIn("(lesson ", memory.show(repo))

        code, out, err = self.cli("memory-edit", "--id", f" {old_id.upper()} ", "--lesson", "Use  two spaces in YAML")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["old"], "[evaluator] Use tabs in YAML")
        self.assertEqual(sorted((s, t) for s, _, t in memory.lessons(path)),
                         [("human", "Keep the public API stable"), ("human", "Use two spaces in YAML")])
        self.assertTrue(path.read_text(encoding="utf-8").startswith(f"# Lessons: {repo}\n"))

        # changing a lesson into one that already exists merges them
        code, _, err = self.cli("memory-edit", "--id", memory.lesson_id("Use two spaces in YAML"),
                                "--lesson", "keep the public API stable")
        self.assertEqual(code, 0, err)
        self.assertEqual([t for _, _, t in memory.lessons(path)], ["keep the public API stable"])

        code, _, err = self.cli("memory-edit", "--id", memory.lesson_id("Keep docs short"), "--remove")
        self.assertEqual(code, 0, err)
        self.assertEqual(memory.lessons(memory.file_for(None)), [])
        index = (memory.root() / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("general.md", index)
        self.assertIn("projects/github-com-owner-repo.md (1 lessons, 1 from you)", index)

        code, _, err = self.cli("memory-edit", "--id", old_id, "--remove")
        self.assertEqual(code, 1)
        self.assertIn(f"no lesson has ID {old_id}", err)
        code, _, err = self.cli("memory-edit", "--id", memory.lesson_id("keep the public API stable"),
                                "--lesson", "   ")
        self.assertEqual(code, 1)
        self.assertIn("the lesson is empty", err)

    def test_a_lesson_saved_in_several_places_is_edited_within_a_run_and_scope(self):
        run = self.new_run()
        lesson = "Prefer small commits"
        lesson_id = memory.lesson_id(lesson)
        memory.add(lesson, "human", run["repo"])
        memory.add(lesson, "human", None)
        memory.add(lesson, "evaluator", "github.com/someone/else")

        code, _, err = self.cli("memory-edit", "--id", lesson_id, "--remove")
        self.assertEqual(code, 1)
        self.assertIn("more than one place", err)
        code, _, err = self.cli("memory-edit", "--run", run["id"], "--id", lesson_id, "--remove")
        self.assertEqual(code, 1)
        self.assertIn("project (", err)
        self.assertIn("general (", err)
        self.assertNotIn("someone-else", err)

        code, out, err = self.cli("memory-edit", "--run", run["id"], "--scope", "project", "--id", lesson_id,
                                  "--lesson", "Prefer small, reviewable commits")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["scope"], "project")
        self.assertEqual([t for _, _, t in memory.lessons(memory.file_for(run["repo"]))],
                         ["Prefer small, reviewable commits"])
        self.assertEqual([t for _, _, t in memory.lessons(memory.file_for(None))], [lesson])
        self.assertEqual([t for _, _, t in memory.lessons(memory.file_for("github.com/someone/else"))], [lesson])

        # task lessons are reachable through the run
        task = memory.context_file("task", run)
        memory.add("Answer in British English", "human", None, path=task)
        self.assertIn("(scope task", memory.show(run["repo"], run, everything=True))
        code, _, err = self.cli("memory-edit", "--run", run["id"], "--id",
                                memory.lesson_id("Answer in British English"), "--remove")
        self.assertEqual(code, 0, err)
        self.assertEqual(memory.lessons(task), [])

    def test_show_lists_every_lesson_only_when_asked(self):
        repo = "github.com/owner/repo"
        for n in range(memory.INDEX_TOP + 2):
            memory.add(f"Lesson number {n}", "evaluator", repo)
        self.assertEqual(memory.show(repo).count("Lesson number"), memory.INDEX_TOP)
        self.assertEqual(memory.show(repo, everything=True).count("Lesson number"), memory.INDEX_TOP + 2)


if __name__ == "__main__":
    unittest.main()
