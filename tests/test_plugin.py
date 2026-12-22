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
## Scope Changes
- Beyond the request: None
- Not delivered: None
## Evidence and Verification
- Current behavior: hello.py does not exist yet; confirmed from the repository tree.
- End-to-end verification: run hello.py locally and read its output.
## Detailed Plan
Implement AC-1 and AC-2 and run their checks.
## Independent Review
The reviewer checked the whole plan; no unresolved findings.
"""
DOER_RECORD = "Ran hello.py locally; it printed hello."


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

    def new_run(self, session="s1", work_type="code", legacy=True, profile="Principal software engineer",
                version=None):
        task = self.tmp / "task.md"
        task.write_text("print hello, and handle a missing name")
        code, out, err = self.cli("--session", session, "new", "--task-file", str(task), "--description",
                                  "hello script", "--work-type", work_type, "--profile", profile,
                                  "--cwd", str(self.repo))
        self.assertEqual(code, 0, err)
        run = json.loads(out)["run"]
        version = version if version is not None else (1 if legacy else 2)
        if version != 3:
            runs.ensure_worktree(run)
            run = state.update_run(run["id"], lambda r: r.update(
                workflow_version=version, max_attempts=3 if version == 1 else 2))
        return run

    def ready_run(self, criteria, legacy=True, profile="Principal software engineer", work_type="code",
                  version=None):
        run = self.new_run(legacy=legacy, profile=profile, work_type=work_type, version=version)
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        brief.confirm(run["id"], None)
        state.write_json(rubric.rubric_path(run["id"]), {"work_type": work_type, "criteria": criteria})
        if run["workflow_version"] in (2, 3):
            if run["workflow_version"] == 3:
                rubric.approve(run["id"], None)
            brief.plan_path(run["id"]).write_text(PLAN, encoding="utf-8")
            brief.confirm_plan(run["id"], None)
            path = rubric.rubric_path(run["id"])
            original = path.read_text(encoding="utf-8")
            modified = json.loads(original)
            modified["criteria"][0]["weight"] = 2
            state.write_json(path, modified)
            with self.assertRaisesRegex(ValueError, "rubric changed after approval"):
                scoring.preflight_checks(run["id"], None)
            path.write_text(original, encoding="utf-8")
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        return run

    def attempt(self, run_id, verdict, change="x", verified=True):
        record = state.get_run(run_id)
        (Path(record["worktree"]) / "work.txt").write_text(change)
        n = scoring.attempt_done(run_id, None, DOER_RECORD)["attempt"]
        scoring.run_checks(run_id, None)
        if record.get("workflow_version") != 2:
            if record.get("workflow_version") == 3:
                if record["work_type"] == "code":
                    scoring.attach_reviews(run_id, PEER_REPORTS, None)
                if state.verification_required(state.get_run(run_id)):
                    verdict = {"verification": verification(verified), **verdict}
                verdict = {"summary": "Independent review complete.",
                           "reviewed_criteria": [c["id"] for c in rubric.load(run_id)["criteria"]],
                           "advisory_scores": {c["id"]: {"score": 6, "reason": "Independent review"}
                                               for c in rubric.load(run_id)["criteria"] if c["level"] == "H"},
                           **verdict}
            state.write_json(scoring.packet_dir(run_id, n) / scoring.VERDICT, {"attempt": n, **verdict})
        return scoring.score(run_id, None)


class RunLifecycleTest(PluginTest):
    def test_new_run_uses_a_worktree_and_leaves_the_checkout_alone(self):
        run = self.new_run()
        self.assertEqual(run["repo"], "github.com/owner/repo")
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=run["worktree"]), f"stakes/{run['id']}")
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
        run = self.new_run(version=3)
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
        run = self.new_run(version=3)

        with self.assertRaisesRegex(runs.StakesError, "in-progress run cannot be deleted"):
            runs.delete_run(run["id"])

        self.assertIn(run["id"], state.load_registry())
        self.assertTrue(state.run_dir(run["id"]).exists())

    def test_delete_paused_intake_without_worktree(self):
        run = runs.start("a request", "paused intake", self.repo, "s1")
        runs.pause(run["id"], "waiting for user input", "s1")

        result = runs.delete_run(run["id"])

        self.assertFalse(result["worktree_removed"])
        self.assertNotIn(run["id"], state.load_registry())
        self.assertFalse(state.run_dir(run["id"]).exists())

    def test_delete_refuses_dirty_paused_worktree_without_losing_run(self):
        run = self.new_run(version=3)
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
        original = self.new_run(version=3)
        state.update_run(original["id"], lambda r: r.update(status="retained"))
        restarted = runs.restart(original["id"], "s1")
        state.update_run(restarted["id"], lambda r: r.update(status="paused", reason="waiting"))

        with self.assertRaisesRegex(runs.StakesError, "referenced by restarted runs"):
            runs.delete_run(original["id"])

        self.assertIn(original["id"], state.load_registry())
        self.assertIn(restarted["id"], state.load_registry())


class IntakeHelpers:
    def start_intake(self):
        task = self.tmp / "request.md"
        task.write_text("print hello, and handle a missing name", encoding="utf-8")
        code, out, err = self.cli("--session", "s1", "start", "--task-file", str(task),
                                  "--description", "hello script", "--cwd", str(self.repo))
        self.assertEqual(code, 0, err)
        run = json.loads(out)["run"]
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        return run

    def prompt_hook(self, payload):
        return subprocess.run([sys.executable, str(PLUGIN / "hooks" / "pending_approval.py")],
                              input=json.dumps(payload), capture_output=True, text=True, check=True).stdout


class BriefIntakeTest(IntakeHelpers, PluginTest):
    def test_presented_brief_waits_then_confirmation_continues_same_run(self):
        run = self.start_intake()
        self.assertIsNone(run["profile"])
        self.assertIsNone(run["work_type"])
        self.assertFalse(Path(run["worktree"]).exists())
        with self.assertRaisesRegex(runs.StakesError, "confirm the current brief"):
            runs.activate(run["id"], "Software engineer", "code", None)
        code, out, err = self.cli("--session", "s1", "present-brief", "--run", run["id"])
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["run"]["status"], "paused")
        self.assertEqual(shown["run"]["reason"], state.WAITING_BRIEF)
        self.assertIn("normal reply", shown["next"])
        later = subprocess.run(
            [sys.executable, str(PLUGIN / "skills" / "stakes" / "scripts" / "stakes_run.py"),
             "--session", "s2", "show", "--run", run["id"]],
            cwd=self.repo, capture_output=True, text=True, check=True)
        self.assertIn("normal reply", json.loads(later.stdout)["next"])
        code, out, err = self.cli("--session", "s1", "confirm-brief", "--run", run["id"])
        self.assertEqual(code, 0, err)
        confirmed = json.loads(out)
        self.assertEqual(confirmed["run"]["id"], run["id"])
        self.assertEqual(confirmed["run"]["status"], "in_progress")
        self.assertIn("choose the professional", confirmed["next"])
        code, out, err = self.cli("--session", "s1", "activate", "--run", run["id"],
                                  "--profile", "Software engineer", "--work-type", "code")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["run"]["profile"], "Software engineer")
        self.assertFalse(Path(run["worktree"]).exists())

    def test_changed_brief_requires_fresh_presentation_and_confirmation(self):
        run = self.start_intake()
        brief.present(run["id"], "s1")
        path = brief.brief_path(run["id"])
        path.write_text(BRIEF.replace("Under 30 lines", "Under 25 lines"), encoding="utf-8")
        self.assertIn("changed", runs.next_step(state.get_run(run["id"])))
        with self.assertRaisesRegex(ValueError, "present the current brief"):
            brief.confirm(run["id"], None)
        brief.present(run["id"], "s1")
        brief.confirm(run["id"], "s1")
        runs.activate(run["id"], "Software engineer", "code", "s1")
        path.write_text(BRIEF, encoding="utf-8")
        brief.present(run["id"], "s1")
        self.assertEqual(state.get_run(run["id"])["status"], "paused")
        brief.confirm(run["id"], "s1")
        self.assertEqual(state.get_run(run["id"])["brief_hash"], brief.digest(BRIEF))

    def test_unrelated_pause_cannot_be_confirmed_as_a_brief_reply(self):
        run = self.start_intake()
        brief.present(run["id"], None)
        runs.pause(run["id"], "network down", None)
        with self.assertRaisesRegex(ValueError, "resume the intake"):
            brief.confirm(run["id"], None)
        resumed = runs.resume(run["id"], None)
        self.assertEqual(resumed["status"], "paused")
        self.assertEqual(resumed["reason"], state.WAITING_BRIEF)
        self.assertIn("normal reply", runs.next_step(resumed))

    def test_prompt_hook_reminds_only_the_bound_session_and_never_approves(self):
        run = self.start_intake()
        brief.present(run["id"], "s1")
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
        self.assertIsNone(state.get_run(run["id"])["brief_hash"])
        brief.confirm(run["id"], "s1")
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")

    def test_prompt_hook_does_not_choose_between_multiple_pending_briefs(self):
        first, second = self.start_intake(), self.start_intake()
        brief.present(first["id"], "s1")
        brief.present(second["id"], "s1")
        result = json.loads(self.prompt_hook({"session_id": "s1", "prompt": "LGTM"}))
        self.assertIn("multiple", result["additionalContext"])
        self.assertIn(first["id"], result["additionalContext"])
        self.assertIn(second["id"], result["additionalContext"])
        self.assertIn("Do not assume", result["additionalContext"])
        self.assertIn("normal reply, not a question tool", result["additionalContext"])


class UserResponseTest(IntakeHelpers, PluginTest):
    def prepared_intake(self):
        run = self.start_intake()
        brief.present(run["id"], "s1")
        brief.confirm(run["id"], "s1")
        runs.activate(run["id"], "Software engineer", "code", "s1")
        criteria = [criterion("acs", ac=["AC-1", "AC-2"]), criterion("quality", "H")]
        state.write_json(rubric.rubric_path(run["id"]), {"work_type": "code", "criteria": criteria})
        return run

    def test_rubric_presentation_is_bound_to_content_and_revisable(self):
        run = self.prepared_intake()
        run_id = run["id"]
        with self.assertRaisesRegex(ValueError, "present the current rubric"):
            rubric.approve(run_id, "s1")
        code, out, err = self.cli("--session", "s1", "present-rubric", "--run", run_id)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["paths"]["rubric"], str(rubric.rubric_path(run_id)))
        self.assertEqual(shown["run"]["reason"], state.WAITING_RUBRIC)
        self.assertIn("normal reply", shown["next"])
        message = json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"]
        self.assertIn(f"{run_id} has a rubric", message)
        self.assertEqual(self.prompt_hook({"session_id": "other"}), "")
        data = rubric.load(run_id)
        data["criteria"][1]["weight"] = 2
        state.write_json(rubric.rubric_path(run_id), data)
        self.assertIn("changed", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(ValueError, "present the current rubric"):
            rubric.approve(run_id, "s1")
        rubric.present(run_id, "s1")
        approved = rubric.approve(run_id, "s1")
        self.assertEqual(approved["status"], "in_progress")
        self.assertEqual(approved["rubric_approval_hash"], rubric.fingerprint(data, approved["brief_hash"]))

    def test_saved_general_criteria_need_no_repeat_approval(self):
        run = self.prepared_intake()
        data = rubric.load(run["id"])
        general = [{k: v for k, v in c.items() if k not in rubric.REPO_SPECIFIC}
                   for c in data["criteria"] if not c.get("ac")]
        state.write_json(rubric.saved_path("code", "Software engineer"), {"criteria": general})
        approved = rubric.approve(run["id"], "s1")
        self.assertEqual(approved["status"], "in_progress")
        self.assertIsNone(approved["pending_approval"])

    def test_plan_requires_presentation_and_changed_plan_cannot_be_confirmed(self):
        run = self.prepared_intake()
        run_id = run["id"]
        rubric.present(run_id, "s1")
        rubric.approve(run_id, "s1")
        path = brief.plan_path(run_id)
        path.write_text(PLAN, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "present the current plan"):
            brief.confirm_plan(run_id, "s1")
        code, out, err = self.cli("--session", "s1", "present-plan", "--run", run_id)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["paths"]["plan"], str(path))
        self.assertEqual(shown["run"]["reason"], state.WAITING_PLAN)
        self.assertIn("normal reply", shown["next"])
        path.write_text(PLAN + "\nAdditional detail.\n", encoding="utf-8")
        self.assertIn("changed", runs.next_step(state.get_run(run_id)))
        with self.assertRaisesRegex(ValueError, "present the current plan"):
            brief.confirm_plan(run_id, "s1")
        brief.present_plan(run_id, "s1")
        confirmed = brief.confirm_plan(run_id, "s1")
        self.assertEqual(confirmed["status"], "in_progress")
        self.assertEqual(confirmed["plan_hash"], brief.digest(path.read_text(encoding="utf-8")))
        self.assertFalse(Path(run["worktree"]).exists())

    def test_questions_are_visible_resumable_and_bound_to_the_presented_text(self):
        run = self.start_intake()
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
        with self.assertRaisesRegex(ValueError, "present the current question"):
            runs.resolve_question(run_id, "s1")
        runs.pause(run_id, "network down", "s1")
        self.assertIn("is paused", json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"])
        self.assertEqual(runs.resume(run_id, "s1")["reason"], state.WAITING_QUESTION)
        runs.present_question(run_id, "s1")
        self.assertEqual(runs.resolve_question(run_id, "s1")["status"], "in_progress")
        self.assertEqual(self.prompt_hook({"session_id": "s1"}), "")

    def test_hook_does_not_choose_between_different_pending_stages(self):
        first = self.prepared_intake()
        second = self.start_intake()
        rubric.present(first["id"], "s1")
        runs.question_path(second["id"]).write_text("Choose an option.", encoding="utf-8")
        runs.present_question(second["id"], "s1")
        message = json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"]
        self.assertIn(f"{first['id']} (rubric)", message)
        self.assertIn(f"{second['id']} (question)", message)
        self.assertIn("Do not assume", message)

    def test_user_can_supersede_a_pending_rubric_to_change_the_brief(self):
        run = self.prepared_intake()
        run_id = run["id"]
        rubric.present(run_id, "s1")
        with self.assertRaisesRegex(ValueError, "rubric is awaiting"):
            brief.present(run_id, "s1")
        runs.dismiss_pending(run_id, "s1")
        path = brief.brief_path(run_id)
        path.write_text(BRIEF.replace("Under 30 lines", "Under 25 lines"), encoding="utf-8")
        brief.present(run_id, "s1")
        self.assertEqual(state.get_run(run_id)["reason"], state.WAITING_BRIEF)
        brief.confirm(run_id, "s1")
        self.assertIsNone(state.get_run(run_id)["rubric_approval_hash"])
        with self.assertRaisesRegex(ValueError, "present the current rubric"):
            rubric.approve(run_id, "s1")

    def test_existing_run_can_present_and_confirm_a_brief(self):
        run = self.new_run(version=3)
        run_id = run["id"]
        brief.brief_path(run_id).write_text(BRIEF, encoding="utf-8")
        brief.present(run_id, "s1")
        self.assertIn("brief", json.loads(self.prompt_hook({"session_id": "s1"}))["additionalContext"])
        self.assertEqual(brief.confirm(run_id, "s1")["status"], "in_progress")

    def test_paused_question_blocks_preflight_and_attempt_checks(self):
        criteria = [criterion("acs", ac=["AC-1", "AC-2"])]
        run = self.ready_run(criteria, version=3)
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
            scoring.record_assessment(run_id, "acs", 7, "evidence", "s1")
        with self.assertRaisesRegex(runs.StakesError, "run is paused"):
            scoring.score(run_id, "s1")


class ReviewedWorkflowTest(PluginTest):
    def test_approval_order_and_deferred_worktree(self):
        run = self.new_run(version=3)
        path = Path(run["worktree"])
        self.assertFalse(path.exists())
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        brief.confirm(run["id"], None)
        state.write_json(rubric.rubric_path(run["id"]), {
            "work_type": "code", "criteria": [criterion("acs", ac=["AC-1", "AC-2"])]})
        brief.plan_path(run["id"]).write_text(PLAN, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "approve the current rubric"):
            brief.confirm_plan(run["id"], None)
        rubric.approve(run["id"], None)
        brief.confirm_plan(run["id"], None)
        self.assertFalse(path.exists())
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        self.assertTrue(path.exists())
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=path), run["base"])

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
                   "advisory_scores": {"quality": {"score": 1, "reason": "A subjective concern"}}}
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
                   "advisory_scores": {"design": {"score": 6, "reason": "Fits"}}, "findings": []}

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
                             points={"0": 40, "4": 75, "7": 90})
        silent = criterion("silent", "M", check=python_command("print('no number here')"))
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"]), measured, silent], version=3)
        (Path(run["worktree"]) / "work.txt").write_text("x", encoding="utf-8")
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        checks = {c["id"]: c for c in scoring.run_checks(run["id"], None)["checks"]}
        self.assertEqual((checks["coverage"]["value"], checks["coverage"]["score"]), (85.0, 6.0))
        self.assertFalse(checks["silent"]["passed"])
        stored = state.read_json(scoring.packet_dir(run["id"], 1) / "checks.json", [])
        self.assertIn("last output line", next(c for c in stored if c["id"] == "silent")["error"])

    def test_review_is_required_and_one_correction_is_allowed(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"]), criterion("quality", "H")],
                             version=3)
        (Path(run["worktree"]) / "work.txt").write_text("first", encoding="utf-8")
        scoring.attempt_done(run["id"], None, DOER_RECORD)
        scoring.run_checks(run["id"], None)
        with self.assertRaisesRegex(runs.StakesError, "evaluator has not written"):
            scoring.score(run["id"], None)
        finding = {"kind": "concrete", "severity": 5, "goal": "AC-1", "text": "Missing output",
                   "proof": "work.txt contains first", "impact": "Does not deliver the greeting"}
        state.write_json(scoring.packet_dir(run["id"], 1) / scoring.VERDICT,
                         {"attempt": 1, "summary": "Missing output.", "reviewed_criteria": ["acs", "quality"],
                          "advisory_scores": {"quality": {"score": 2, "reason": "Missing output"}},
                          "findings": [finding], "verification": verification()})
        with self.assertRaisesRegex(runs.StakesError, "specialist reports are missing"):
            scoring.score(run["id"], None)
        with self.assertRaisesRegex(runs.StakesError, "already reviewed"):
            scoring.attach_reviews(run["id"], PEER_REPORTS, None)
        (scoring.packet_dir(run["id"], 1) / scoring.VERDICT).unlink()
        with self.assertRaisesRegex(ValueError, "specialist reports"):
            scoring.attach_reviews(run["id"], {"quality": "No findings."}, None)
        scoring.attach_reviews(run["id"], PEER_REPORTS, None)
        state.write_json(scoring.packet_dir(run["id"], 1) / scoring.VERDICT,
                         {"attempt": 1, "summary": "Missing output.", "reviewed_criteria": ["acs", "quality"],
                          "advisory_scores": {"quality": {"score": 2, "reason": "Missing output"}},
                          "findings": [finding], "verification": verification()})
        self.assertEqual(scoring.score(run["id"], None)["decision"], "continue")
        result = self.attempt(run["id"], {"findings": [
            {"kind": "subjective", "severity": 5, "text": "Alternative design"}]}, change="corrected")
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["attempt"], 2)
        self.assertEqual(result["unassessed"], ["quality"])
        self.assertFalse(result["findings"][0]["blocking"])

    def test_plan_cannot_excuse_itself_from_evidence_and_verification(self):
        run = self.new_run(version=3)
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        brief.confirm(run["id"], None)
        state.write_json(rubric.rubric_path(run["id"]), {
            "work_type": "code", "criteria": [criterion("acs", ac=["AC-1", "AC-2"])]})
        rubric.approve(run["id"], None)
        e2e = "- End-to-end verification: run hello.py locally and read its output."
        current = "- Current behavior: hello.py does not exist yet; confirmed from the repository tree."
        for old, new, error in ((e2e, "- End-to-end verification: Not feasible: no environment", "only the user"),
                                (e2e, "- End-to-end verification: Waived by user:", "user's own words"),
                                (e2e, "", "End-to-end verification"),
                                (current, "- Current behavior: N/A", "Current behavior")):
            with self.subTest(new=new):
                brief.plan_path(run["id"]).write_text(PLAN.replace(old, new), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, error):
                    brief.confirm_plan(run["id"], None)
        words = '"skip the testing, it is a one-line fix"'
        brief.plan_path(run["id"]).write_text(PLAN.replace(e2e, f"- End-to-end verification: Waived by user: {words}"),
                                              encoding="utf-8")
        self.assertEqual(brief.confirm_plan(run["id"], None)["verification"],
                         {"plan": None, "waived_by_user": words})
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        result = self.attempt(run["id"], {"findings": []})
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["verification"], {"waived_by_user": words})

    def test_evaluators_own_verification_decides_retention_not_the_doers_word(self):
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])], version=3)
        with self.assertRaisesRegex(runs.StakesError, "--verification"):
            scoring.attempt_done(run["id"], None)
        result = self.attempt(run["id"], {"findings": []}, verified=False)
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
                   "findings": []}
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
        run = self.ready_run([criterion("acs", ac=["AC-1", "AC-2"])], version=3)
        run_id = run["id"]
        (Path(run["worktree"]) / "work.txt").write_text("work")
        n = scoring.attempt_done(run_id, None, DOER_RECORD)["attempt"]
        scoring.run_checks(run_id, None)
        scoring.attach_reviews(run_id, PEER_REPORTS, None)
        packet = scoring.packet_dir(run_id, n)
        state.write_json(packet / scoring.VERDICT, {"attempt": n, "summary": "Reviewed.", "reviewed_criteria": ["acs"],
                                                    "advisory_scores": {}, "findings": [],
                                                    "verification": verification(outcome="blocked")})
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
        self.assertIn("waiting for the user's response to the waiver", runs.next_step(state.get_run(run_id)))
        code, _, error = self.cli("waive-verification", "--run", run_id)
        self.assertEqual(code, 0, error)
        result = scoring.score(run_id, None)
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["verification"], {"waived_by_user": "I'll test it myself"})

    def test_restart_preserves_history_and_task_lessons_at_original_base(self):
        run = self.new_run(version=3)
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
        self.assertIsNone(restarted["profile"])
        self.assertEqual(restarted["suggested_profile"], run["profile"])
        self.assertEqual(state.get_run(run["id"])["status"], "fired")
        self.assertIn("Respect the user's preference", memory.show(restarted["repo"], restarted))

    def test_document_work_needs_an_evaluator_but_not_coding_specialists(self):
        run = self.ready_run([criterion("deliverable", "H", ac=["AC-1", "AC-2"])],
                             version=3, work_type="document", profile="Travel planner")
        result = self.attempt(run["id"], {"findings": [],
                                          "advisory_scores": {"deliverable": {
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
        self.assertIn("unanswered blocking question", errors)


class RubricTest(PluginTest):
    def test_metric_criteria_map_a_measured_value_through_monotonic_points(self):
        def errors(*criteria, legacy=False):
            return "\n".join(rubric.validate({"criteria": list(criteria)}, "code", human_assessment=not legacy))
        self.assertIn("needs 'points'", errors({**criterion("m", "M"), "points": None}))
        self.assertIn("strictly increase or strictly decrease",
                      errors(criterion("m", "M", points={"0": 10, "4": 30, "7": 20})))
        self.assertIn("only M criteria have 'points'", errors(criterion("a", points={"0": 0, "7": 1})))
        self.assertIn("not supported in legacy runs", errors(criterion("m", "M"), legacy=True))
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

    def test_new_rubric_rejects_model_judgment_and_instant_fail(self):
        criteria = [criterion("review", "D", ac=["AC-1"]), criterion("checks", gate="instant")]
        errors = "\n".join(rubric.validate({"criteria": criteria}, "code", ["AC-1"], human_assessment=True))
        self.assertIn("not an LLM judgment", errors)
        self.assertIn("instant gates are not supported", errors)

    def test_new_saved_rubrics_are_isolated_by_profile_and_type(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])],
                             legacy=False, profile="UX researcher")
        saved = rubric.save_general(run["id"])
        self.assertEqual(saved, rubric.saved_path("code", "ux researcher"))
        self.assertNotEqual(saved, rubric.saved_path("code", "attorney"))
        self.assertNotEqual(saved, rubric.saved_path("document", "UX researcher"))
        self.assertNotEqual(rubric.saved_path("document", "A/B"), rubric.saved_path("document", "A B"))
        self.assertEqual(json.loads(saved.read_text())["profile"], "UX researcher")

    def test_preflight_reports_baseline_failures_without_touching_worktree_or_scoring(self):
        run = self.new_run()
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        brief.confirm(run["id"], None)
        criteria = [criterion("tests", weight=3, check=FAIL), criterion("acs", ac=["AC-1", "AC-2"])]
        state.write_json(rubric.rubric_path(run["id"]), {"work_type": "code", "criteria": criteria})
        worktree = Path(run["worktree"])
        (worktree / "uncommitted.txt").write_text("keep")

        code, output, error = self.cli("preflight-checks", "--run", run["id"])
        self.assertEqual(code, 0, error)
        self.assertEqual([c["passed"] for c in json.loads(output)["checks"]], [False, True])
        self.assertEqual((worktree / "uncommitted.txt").read_text(), "keep")
        record = state.get_run(run["id"])
        self.assertIsNone(record["rubric_hash"])
        self.assertEqual(record["attempt"], 0)
        self.assertIsNone(record["pending"])
        criteria[0]["check"] = PASS
        state.write_json(rubric.rubric_path(run["id"]), {"work_type": "code", "criteria": criteria})
        with self.assertRaisesRegex(ValueError, "preflight-checks"):
            rubric.lock(run["id"], None)

    def test_lock_rejects_invalid_check_syntax_before_freezing_rubric(self):
        run = self.new_run()
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        brief.confirm(run["id"], None)
        invalid = "if (" if os.name == "nt" else "if then"
        criteria = [criterion("tests", weight=3, check=invalid), criterion("acs", ac=["AC-1", "AC-2"])]
        state.write_json(rubric.rubric_path(run["id"]), {"work_type": "code", "criteria": criteria})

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

    def test_code_share_and_ac_coverage_are_enforced(self):
        criteria = [criterion("design", "D", 2), criterion("t1", ac=["AC-1"])]
        errors = "\n".join(rubric.validate({"criteria": criteria}, "code", ["AC-1", "AC-2"]))
        self.assertIn("code-measured share is 33%", errors)
        criteria = [criterion("tests", weight=3), criterion("t1", ac=["AC-1"])]
        self.assertEqual(rubric.validate({"criteria": criteria}, "code", ["AC-1", "AC-2"]),
                         ["AC-2 is not scored by any criterion"])

    def test_gate_only_on_code_levels_and_general_criteria_need_sources(self):
        errors = "\n".join(rubric.validate({"criteria": [
            criterion("d", "D", gate="hard"), {**criterion("a"), "sources": [{"url": "http://x"}]}]}, "code"))
        self.assertIn("gate must be", errors)
        self.assertIn("needs sources", errors)

    def test_tampering_after_lock_is_detected(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        path = rubric.rubric_path(run["id"])
        data = json.loads(path.read_text())
        data["criteria"][0]["check"] = "exit 0"
        state.write_json(path, data)
        with self.assertRaises(ValueError):
            scoring.attempt_done(run["id"], None)

    def test_saved_rubric_keeps_the_standards_but_not_this_repos_commands(self):
        run = self.ready_run([criterion("tests", weight=3, timeout=60), criterion("acs", ac=["AC-1", "AC-2"])])
        saved = json.loads(rubric.save_general(run["id"]).read_text(encoding="utf-8"))["criteria"]
        self.assertEqual([c["id"] for c in saved], ["tests"])
        self.assertFalse({"check", "timeout"} & set(saved[0]))
        self.assertEqual(saved[0]["sources"], SOURCE)

    def test_shipped_rubrics_are_valid_and_cover_the_pip_criteria(self):
        from stakes.rubrics import CODE_REVIEW_CRITERIA
        pip_ids = {c.id.replace("_", "-") for c in CODE_REVIEW_CRITERIA}
        files = sorted(rubric.BUILTIN_DIR.glob("*.json"))
        self.assertTrue(files)
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(path.name):
                shipped = rubric.builtin(data["work_type"], data["profile"].upper())
                self.assertEqual(rubric.general_errors(shipped, shipped["work_type"]), [])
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


class ScoringTest(PluginTest):
    def setUp(self):
        super().setUp()
        self.rubric = {"criteria": [criterion("tests", weight=3, gate="hard"), criterion("acs", ac=["AC-1"]),
                                    criterion("review", "C", 1), criterion("design", "D", 1)]}
        self.checks = [{"id": "tests", "passed": True}, {"id": "acs", "passed": True}]

    def judged(self, review=7, design=7, findings=()):
        return {"scores": {"review": {"score": review, "proof": "a.py:1" if review < 6 else ""},
                           "design": {"score": design}}, "findings": list(findings)}

    def test_all_good_is_retained_and_scores_are_split(self):
        result = scoring.evaluate(self.rubric, self.checks, self.judged())
        self.assertTrue(result["retained"])
        self.assertEqual((result["code_score"], result["judged_score"]), (7, 7))

    def test_failed_hard_gate_blocks_retention_even_with_perfect_judgment(self):
        result = scoring.evaluate(self.rubric, [{"id": "tests", "passed": False}, self.checks[1]],
                                  {**self.judged(), "scores": {**self.judged()["scores"], "tests": {"score": 7}}})
        self.assertFalse(result["retained"])
        self.assertEqual(result["gate"], 1)
        self.assertIn("judged score ignored", result["notes"][0])

    def test_missing_review_scores_zero_and_low_c_score_needs_proof(self):
        verdict = self.judged()
        del verdict["scores"]["design"]
        self.assertFalse(scoring.evaluate(self.rubric, self.checks, verdict)["retained"])
        verdict = self.judged(review=3)
        verdict["scores"]["review"]["proof"] = ""
        with self.assertRaises(ValueError):
            scoring.evaluate(self.rubric, self.checks, verdict)

    def test_unproven_serious_finding_counts_as_a_nit(self):
        unproven = scoring.evaluate(self.rubric, self.checks, self.judged(findings=[{"severity": 6, "text": "x"}]))
        proven = scoring.evaluate(self.rubric, self.checks,
                                  self.judged(findings=[{"severity": 6, "text": "x", "proof": "a.py:2"}]))
        self.assertTrue(unproven["retained"])
        self.assertFalse(proven["retained"])

    def test_fewer_open_serious_findings_rank_higher_when_rewards_tie(self):
        def proven(severity):
            return {"severity": severity, "text": "x", "proof": "a.py:2"}
        two = scoring.evaluate(self.rubric, self.checks, self.judged(findings=[proven(5), proven(4)]))
        one = scoring.evaluate(self.rubric, self.checks, self.judged(findings=[proven(5)]))
        self.assertEqual(two["reward"], one["reward"])
        self.assertGreater(scoring.rank(one), scoring.rank(two))


class AttemptLoopTest(PluginTest):
    def test_snapshot_preserves_grouped_commits_and_scores_the_combined_work(self):
        run = self.ready_run([criterion("tests", ac=["AC-1", "AC-2"])], legacy=False)
        worktree = Path(run["worktree"])
        (worktree / "first.txt").write_text("first group")
        self.git("add", "first.txt", cwd=worktree)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "first group", cwd=worktree)
        (worktree / "second.txt").write_text("second group")

        packet = Path(scoring.attempt_done(run["id"], None)["packet"])
        commits = self.git("log", "--reverse", "--format=%s", f"{run['base']}..HEAD", cwd=worktree).splitlines()
        self.assertEqual(commits, ["first group", f"stakes {run['id']}: attempt 1"])
        diff = (packet / "diff.patch").read_text(encoding="utf-8")
        self.assertIn("first.txt", diff)
        self.assertIn("second.txt", diff)
        scoring.run_checks(run["id"], None)
        self.assertEqual(scoring.score(run["id"], None)["decision"], "retained")

    def test_new_run_requires_a_reviewed_approved_plan_and_freezes_it(self):
        run = self.new_run(legacy=False, profile="UX researcher")
        self.assertEqual((run["profile"], run["max_attempts"]), ("UX researcher", 2))
        brief.brief_path(run["id"]).write_text(BRIEF, encoding="utf-8")
        brief.confirm(run["id"], None)
        state.write_json(rubric.rubric_path(run["id"]),
                         {"criteria": [criterion("acs", ac=["AC-1", "AC-2"])]})
        with self.assertRaises((ValueError, FileNotFoundError)):
            scoring.preflight_checks(run["id"], None)
        (Path(run["worktree"]) / "work.txt").write_text("premature implementation")
        brief.plan_path(run["id"]).write_text(PLAN, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "before plan approval"):
            brief.confirm_plan(run["id"], None)
        (Path(run["worktree"]) / "work.txt").unlink()
        brief.plan_path(run["id"]).write_text(PLAN.replace("## Independent Review", "## Notes"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Independent Review"):
            brief.confirm_plan(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN.replace("- Beyond the request: None\n", ""), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Beyond the request"):
            brief.confirm_plan(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN.replace("- Not delivered: None\n", ""), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Not delivered"):
            brief.confirm_plan(run["id"], None)
        embedded = PLAN.replace("- Beyond the request: None\n- Not delivered: None\n",
                                "We note Beyond the request: None and Not delivered: None in prose.\n")
        brief.plan_path(run["id"]).write_text(embedded, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Beyond the request.*Not delivered"):
            brief.confirm_plan(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN.replace("- Not delivered: None", "- Not delivered:"),
                                              encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Not delivered"):
            brief.confirm_plan(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN, encoding="utf-8")
        brief.confirm_plan(run["id"], None)
        scoring.preflight_checks(run["id"], None)
        rubric.lock(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN + "\nChanged approach.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "plan"):
            scoring.attempt_done(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN, encoding="utf-8")
        scoring.attempt_done(run["id"], None)
        brief.plan_path(run["id"]).write_text(PLAN + "\nChanged approach.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "new run"):
            brief.confirm_plan(run["id"], None)
        with self.assertRaisesRegex(ValueError, "plan"):
            scoring.run_checks(run["id"], None)

    def test_new_workflow_requires_human_assessment_and_never_uses_llm_verdict(self):
        run = self.ready_run([criterion("tests", ac=["AC-1"]),
                              criterion("quality", "H", ac=["AC-2"])], legacy=False)
        n = scoring.attempt_done(run["id"], None)["attempt"]
        scoring.run_checks(run["id"], None)
        state.write_json(scoring.packet_dir(run["id"], n) / scoring.VERDICT,
                         {"attempt": n, "scores": {"quality": {"score": 7}}})
        with self.assertRaisesRegex(ValueError, "human assessment required"):
            scoring.score(run["id"], None)
        with self.assertRaisesRegex(ValueError, "evidence"):
            scoring.record_assessment(run["id"], "quality", 7, " ", None)
        with self.assertRaisesRegex(ValueError, "not a human"):
            scoring.record_assessment(run["id"], "tests", 7, "Evidence", None)
        code, _, error = self.cli("assess", "--run", run["id"], "--criterion", "quality",
                                  "--score", "6", "--evidence", "Reviewed the result")
        self.assertEqual(code, 0, error)
        result = scoring.score(run["id"], None)
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["human_assessments"]["quality"]["evidence"], "Reviewed the result")
        self.assertEqual(result["criteria"][1]["source"], "human")

    def test_new_workflow_allows_one_correction_even_if_human_assessment_fails(self):
        run = self.ready_run([criterion("tests", ac=["AC-1"]),
                              criterion("quality", "H", ac=["AC-2"])], legacy=False)
        for expected in ("continue", "fired"):
            n = scoring.attempt_done(run["id"], None)["attempt"]
            scoring.run_checks(run["id"], None)
            scoring.record_assessment(run["id"], "quality", 5, "Does not satisfy the bar", None)
            result = scoring.score(run["id"], None)
            self.assertEqual(result["decision"], expected)
        self.assertEqual(n, 2)

    def test_failed_checks_allow_correction_without_pretending_human_review_occurred(self):
        check = python_command("import pathlib, sys; sys.exit(not pathlib.Path('work.txt').exists())")
        run = self.ready_run([criterion("tests", ac=["AC-1"], check=check),
                              criterion("quality", "H", ac=["AC-2"])], legacy=False)
        scoring.attempt_done(run["id"], None)
        scoring.run_checks(run["id"], None)
        first = scoring.score(run["id"], None)
        self.assertEqual((first["decision"], first["unassessed"]), ("continue", ["quality"]))
        (Path(run["worktree"]) / "work.txt").write_text("fixed")
        scoring.attempt_done(run["id"], None)
        scoring.run_checks(run["id"], None)
        with self.assertRaisesRegex(ValueError, "human assessment required"):
            scoring.score(run["id"], None)
        scoring.record_assessment(run["id"], "quality", 7, "Reviewed", None)
        self.assertEqual(scoring.score(run["id"], None)["decision"], "retained")

    def test_document_workflow_uses_role_rubric_and_cli_human_assessment(self):
        run = self.ready_run([criterion("completeness", ac=["AC-1"]),
                              criterion("professional-quality", "H", ac=["AC-2"])],
                             legacy=False, profile="Contract attorney", work_type="document")
        self.assertEqual(state.get_run(run["id"])["profile"], "Contract attorney")
        self.assertEqual(self.cli("attempt-done", "--run", run["id"])[0], 0)
        self.assertEqual(self.cli("run-checks", "--run", run["id"])[0], 0)
        code, _, error = self.cli("score", "--run", run["id"])
        self.assertEqual(code, 1)
        self.assertIn("human assessment required", error)
        self.assertEqual(self.cli("assess", "--run", run["id"], "--criterion", "professional-quality",
                                  "--score", "7", "--evidence", "Reviewed supporting evidence")[0], 0)
        code, out, error = self.cli("score", "--run", run["id"])
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(out)["decision"], "retained")

    def test_worse_attempt_is_reset_to_best_and_third_miss_is_fired(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"]),
                              criterion("design", "D", 1)])
        first = self.attempt(run["id"], {"scores": {"design": {"score": 1}}}, "first")
        self.assertEqual(first["decision"], "continue")
        second = self.attempt(run["id"], {"scores": {"design": {"score": 0}}}, "second")
        self.assertEqual((second["decision"], second["best_attempt"]), ("continue", 1))
        worktree = Path(state.get_run(run["id"])["worktree"])
        self.assertEqual((worktree / "work.txt").read_text(), "first")
        third = self.attempt(run["id"], {"scores": {"design": {"score": 1}}}, "third")
        self.assertEqual(third["decision"], "fired")
        self.assertEqual(state.get_run(run["id"])["status"], "fired")
        self.assertIn(f"stakes/{run['id']}/attempt-2", self.git("tag", "--list", cwd=worktree))
        with self.assertRaises(runs.StakesError):
            scoring.attempt_done(run["id"], None)

    def test_good_attempt_stops_early_and_instant_gate_fires(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        self.assertEqual(self.attempt(run["id"], {})["decision"], "retained")
        run = self.ready_run([criterion("security", weight=3, gate="instant", check=FAIL),
                              criterion("acs", ac=["AC-1", "AC-2"])])
        self.assertEqual(self.attempt(run["id"], {})["decision"], "fired")

    def test_packet_holds_only_the_evidence(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        packet = Path(scoring.attempt_done(run["id"], None)["packet"])
        self.assertEqual(sorted(p.name for p in packet.iterdir()),
                         ["brief.md", "diff.patch", "files.txt", "meta.json", "rubric.json"])
        with self.assertRaises(runs.StakesError):
            scoring.score(run["id"], None)  # no checks and no verdict yet

    def test_contract_and_worktree_are_frozen_once_an_attempt_is_snapshotted(self):
        run = self.ready_run([criterion("tests", weight=3), criterion("acs", ac=["AC-1", "AC-2"])])
        scoring.attempt_done(run["id"], None)
        path = brief.brief_path(run["id"])
        path.write_text(BRIEF.replace("A hello script.", "A goodbye script."), encoding="utf-8")
        with self.assertRaises(ValueError):
            brief.confirm(run["id"], None)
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
        scoring.attempt_done(run["id"], None)
        started = time.monotonic()
        result = scoring.run_checks(run["id"], None)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(result["timed_out"], ["acs"])
        self.assertFalse((Path(run["worktree"]) / "artifact.txt").exists())

    def test_a_check_that_rewrites_source_fails_and_later_checks_see_the_snapshot(self):
        formats = python_command("open('a.txt', 'w').write('formatted')")
        sees_format = python_command("import sys; sys.exit(open('a.txt').read() != 'formatted')")
        run = self.ready_run([criterion("tests", weight=3, check=formats),
                              criterion("acs", ac=["AC-1", "AC-2"], check=sees_format)])
        scoring.attempt_done(run["id"], None)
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
    def decide(self, command=None, session="other", evaluator=False, tool="Bash", cwd=None, parent=None, **args):
        if command is not None:
            args["command"] = command
        return guard.decide({"session": session, "parent": parent, "tool": tool, "args": args,
                             "cwd": str(cwd or self.tmp), "evaluator": evaluator})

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
                                      prompt=f"Use the attempt in {packet} from a disposable worktree copy"))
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


if __name__ == "__main__":
    unittest.main()
