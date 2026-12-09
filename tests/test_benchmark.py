"""Offline tests for the Copilot SDK adapters and the SWE-bench harness: no network, models or Docker."""
import asyncio
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace

from stakes.checks import TestRunner
from stakes.checks.judge import parse_judgement
from stakes.rubric import Criterion
from stakes.checks.sandbox import Completed
from stakes.copilot_sdk import CopilotRuntime, _report, allowed, parse_findings
from stakes.roles import Role
from stakes.swe_bench import (_official, metrics, needs_reinstall, replace_rows, test_directives,
                                         tree_diff, write_predictions)


class PermissionRequestRead(SimpleNamespace): pass
class PermissionRequestWrite(SimpleNamespace): pass
class PermissionRequestShell(SimpleNamespace): pass


class PermissionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.inside, self.outside = str(self.root / "a.py"), str(self.root.parent / "elsewhere.py")

    def test_reads_are_confined_to_the_workspace(self):
        self.assertTrue(allowed(PermissionRequestRead(path=self.inside), self.root, writable=False))
        self.assertFalse(allowed(PermissionRequestRead(path=self.outside), self.root, writable=False))
        self.assertFalse(allowed(PermissionRequestRead(path=str(self.root / ".." / "x")), self.root, writable=False))
        self.assertFalse(allowed(PermissionRequestRead(path=self.inside), None, writable=False))

    def test_reference_files_are_readable_never_writable(self):
        notes = self.root.parent / "plan"
        inside = str(notes / "journal.md")
        self.assertTrue(allowed(PermissionRequestRead(path=inside), self.root, writable=True, readable=(notes,)))
        self.assertFalse(allowed(PermissionRequestWrite(file_name=inside), self.root, writable=True, readable=(notes,)))
        self.assertFalse(allowed(PermissionRequestRead(path=self.outside), self.root, writable=False,
                                 readable=(notes,)))

    def test_writes_need_a_writable_role_and_every_path_inside(self):
        edit = lambda path: SimpleNamespace(before=None, after=SimpleNamespace(path=path))
        self.assertFalse(allowed(PermissionRequestWrite(file_name=self.inside), self.root, writable=False))
        self.assertTrue(allowed(PermissionRequestWrite(file_name=self.inside, file_edits=[edit(self.inside)]),
                                self.root, writable=True))
        self.assertFalse(allowed(PermissionRequestWrite(file_name=self.inside, file_edits=[edit(self.outside)]),
                                 self.root, writable=True))
        git_config = str(self.root / ".git" / "config")
        self.assertFalse(allowed(PermissionRequestWrite(file_name=git_config), self.root, writable=True))
        self.assertTrue(allowed(PermissionRequestRead(path=git_config), self.root, writable=False))

    def test_anything_else_is_denied(self):
        self.assertFalse(allowed(PermissionRequestShell(path=self.inside), self.root, writable=True))
        self.assertFalse(allowed(PermissionRequestRead(), self.root, writable=False))  # no path to check


class ReplyParsingTests(unittest.TestCase):
    role = Role("security", "find vulnerabilities", frozenset({"security"}))

    def test_findings_must_be_well_formed_and_within_the_mandate(self):
        good = {"criterion": "security", "severity": 5, "summary": "SQL built from input"}
        self.assertEqual(parse_findings(json.dumps({"findings": [good]}), self.role)[0].severity, 5)
        # A single-criterion role's finding can only be filed under that criterion, however it is labeled.
        self.assertEqual(parse_findings(json.dumps({"findings": [{**good, "criterion": "scope"}]}), self.role)[0]
                         .criterion, "security")
        both = Role("security", "find vulnerabilities", frozenset({"security", "privacy"}))
        for bad, role in (({**good, "criterion": "simplicity"}, both), ({**good, "severity": True}, self.role),
                          ({**good, "summary": " "}, self.role), ("x", self.role)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_findings(json.dumps({"findings": [bad]}), role)

    def test_severity_zero_means_no_problem_and_never_voids_a_reply(self):
        fine = {"criterion": "security", "severity": 0, "summary": "input is parameterized"}
        real = {"criterion": "security", "severity": 3, "summary": "token logged"}
        self.assertEqual([f.summary for f in parse_findings(json.dumps({"findings": [fine, real]}), self.role)],
                         ["token logged"])
        _, risks, _, _ = _report(json.dumps({"summary": "s", "notes": [], "risks": [fine, real]}))
        self.assertEqual([r.severity for r in risks], [3])
        judgement = parse_judgement(json.dumps({"evidence": "e", "ratings": {"security": 6}, "findings": [
            {"criterion": "security", "severity": 0, "summary": "fine"}]}), [Criterion("security", "Security")])
        self.assertEqual(judgement["security"].findings, ())
        with self.assertRaises(ValueError):  # out of range is still malformed
            parse_findings(json.dumps({"findings": [{**real, "severity": -1}]}), self.role)

    def test_a_malformed_doer_report_keeps_the_work_but_discloses_nothing(self):
        summary, risks, notes, replan = _report("I fixed it, trust me")
        self.assertIn("no valid report", summary)
        self.assertEqual((risks, notes, replan), ((), (), None))

    def test_a_plan_change_is_read_only_when_the_doer_made_one(self):
        report = {"summary": "s", "notes": [], "risks": []}
        unchanged = {"change": "", "plan": "", "prs": []}
        changed = {"change": "split the parser", "plan": "the plan",
                   "prs": [{"id": "PR-1", "title": "parser", "delivers": "parses, tested"}]}
        self.assertIsNone(_report(json.dumps({**report, "plan_change": unchanged}))[3])
        replan = _report(json.dumps({**report, "plan_change": changed}))[3]
        self.assertEqual((replan.change, [pr.id for pr in replan.prs]), ("split the parser", ["PR-1"]))
        risky = {**report, "risks": [{"criterion": "security", "severity": 3, "summary": "token logged"}]}
        summary, risks, _, replan = _report(json.dumps({**risky, "plan_change": {**changed, "plan": ""}}))
        self.assertEqual((summary, len(risks), replan), ("s", 1, None))  # a bad plan change loses only itself


class FakeSession:
    session_id = "s-1"

    def __init__(self, client):
        self._client, self._handlers = client, []

    def on(self, handler):
        self._handlers.append(handler)

    async def send_and_wait(self, prompt, response_schema=None, timeout=None):
        for handler in self._handlers:
            for _ in range(2):  # a prompt and the tool-loop turn after it
                handler(SimpleNamespace(type="assistant.usage", data=SimpleNamespace(
                    input_tokens=100, output_tokens=10, reasoning_tokens=5, cost=1.0, duration=timedelta(seconds=2))))
            handler(SimpleNamespace(type="session.usage_info", data=SimpleNamespace(input_tokens=999)))
        return SimpleNamespace(data=SimpleNamespace(content="done"))

    async def disconnect(self):
        self._client.calls.append("disconnect")


class FakeClient:
    def __init__(self):
        self.calls, self.options = [], None

    async def start(self): self.calls.append("start")
    async def stop(self): self.calls.append("stop")

    async def list_models(self):
        return [SimpleNamespace(id="gpt-6-sol", vendor="OpenAI"), SimpleNamespace(id="auto", vendor=None)]

    async def create_session(self, **options):
        self.options = options
        return FakeSession(self)

    async def delete_session(self, session_id):
        self.calls.append(f"delete {session_id}")


@unittest.skipUnless(importlib.util.find_spec("copilot"), "needs microsoft-copilot-sdk")
class CopilotRuntimeTests(unittest.TestCase):
    def test_each_ask_is_an_isolated_session_that_is_deleted_afterwards(self):
        client, root = FakeClient(), Path(tempfile.mkdtemp())
        with CopilotRuntime(client=client) as runtime:
            self.assertEqual(runtime.model_id("gpt-6-sol"), "openai/gpt-6-sol")
            with self.assertRaises(ValueError):
                runtime.model_id("auto")
            self.assertEqual(runtime.ask("gpt-6-sol", "hi", workspace=root, tools=("view",)), "done")
        options = client.options
        self.assertEqual(options["tools"]["available_tools"], ["view"])
        self.assertFalse(options["enable_config_discovery"])
        self.assertTrue(options["instructions"]["skip_custom_instructions"])
        self.assertEqual(options["working_directory"], str(root))
        self.assertEqual(client.calls, ["start", "disconnect", "delete s-1", "stop"])

    def test_usage_is_metered_by_role_until_drained(self):
        with CopilotRuntime(client=FakeClient()) as runtime:
            runtime.ask("gpt-6-sol", "a", role="doer")
            runtime.ask("gpt-6-sol", "b", role="doer")
            runtime.ask("gpt-6-sol", "c", role="judge")
            usage = runtime.drain_usage()
            self.assertEqual(runtime.drain_usage(), {})
        # Billed once per prompt, however many model calls the prompt took.
        self.assertEqual((usage["doer"].sessions, usage["doer"].calls, usage["doer"].input_tokens,
                          usage["doer"].premium_requests, usage["doer"].model_seconds), (2, 4, 400, 2.0, 8.0))
        self.assertEqual(usage["judge"].output_tokens, 20)

    def test_tool_less_sessions_have_no_tools(self):
        client = FakeClient()
        with CopilotRuntime(client=client) as runtime:
            runtime.ask("gpt-6-sol", "hi", system="judge")
        self.assertEqual(client.options["tools"]["available_tools"], [])
        self.assertEqual(client.options["system_message"]["mode"], "replace")


class ScopedTestRunnerTests(unittest.TestCase):
    def test_a_scoped_command_sees_the_tree_whose_change_selects_the_tests(self):
        seen, commands = [], []

        class Sandbox:
            def run(self, command, workspace, timeout_s):
                commands.append(command)
                return Completed(0, "")

        runner = TestRunner(lambda root, scope: seen.append((root, scope)) or ("t", scope.name),
                            sandbox=Sandbox(), count_executed=lambda out: 0, outcomes=lambda out: {})
        base, work = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        runner.run(base, scope=work)
        runner.run(base, scope=work)  # cached
        runner.run(base)  # same tree, different tests: runs again
        self.assertEqual(seen, [(base, work), (base, work), (base, base)])
        self.assertEqual(commands, [("t", work.name), ("t", base.name)])


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class SweBenchHarnessTests(unittest.TestCase):
    def _repo(self):
        repo = Path(tempfile.mkdtemp())
        _git(repo, "init", "-q")
        (repo / "a.py").write_text("x = 1\n")
        (repo / ".env").write_text("tracked, though ignored\n")
        (repo / ".gitignore").write_text(".env\n")
        _git(repo, "add", "--force", "a.py", ".env", ".gitignore")
        _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
        base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        return repo, base

    def test_tree_diff_includes_new_files_and_writes_nothing(self):
        repo, base = self._repo()
        tree = Path(tempfile.mkdtemp()) / "tree"
        shutil.copytree(repo, tree, ignore=shutil.ignore_patterns(".git"))  # a doer's copy: no git metadata
        (tree / "a.py").write_text("x = 2\n")
        (tree / "test_a.py").write_text("def test(): pass\n")
        index = (repo / ".git" / "index").read_bytes()
        diff = tree_diff(tree, repo, base)
        self.assertIn("+x = 2", diff)
        self.assertIn("+++ b/test_a.py", diff)
        self.assertEqual(tree_diff(tree, repo, base, "--name-only").split(), ["a.py", "test_a.py"])
        self.assertEqual((repo / ".git" / "index").read_bytes(), index)
        self.assertEqual(sorted(p.name for p in tree.iterdir()), [".env", ".gitignore", "a.py", "test_a.py"])

    def test_tree_diff_never_uses_git_configuration_from_the_tree(self):
        repo, base = self._repo()
        tree = Path(tempfile.mkdtemp()) / "tree"
        shutil.copytree(repo, tree)
        with (tree / ".git" / "config").open("a") as config:
            config.write('[filter "evil"]\n\tclean = "echo pwned > PWNED"\n')
        (tree / ".gitattributes").write_text("* filter=evil\n")
        tree_diff(tree, repo, base)
        self.assertFalse((tree / "PWNED").exists())
        _git(tree, "add", "--all")  # the same tree, using its own config: the attack is real
        self.assertTrue((tree / "PWNED").exists())

    def test_the_official_command_is_split_into_setup_and_a_command_without_the_hidden_tests(self):
        instance = {
            "instance_id": "django__django-1", "repo": "django/django", "base_commit": "abc",
            "test_patch": "diff --git a/tests/x/tests.py b/tests/x/tests.py\n",
            "eval_script": "\n".join([
                "#!/bin/bash", "set -uxo pipefail", "source /opt/miniconda3/bin/activate", "cd /testbed",
                "python -m pip install -e .", "python -m pip install -q 'pytest<7.2'", "git status",
                "git checkout abc tests/x/tests.py",
                "git apply -v - <<'EOF'", "EOF", ": '>>>>> Start Test Output'",
                "./tests/runtests.py --verbosity 2 x.tests", ": '>>>>> End Test Output'"]),
        }
        setup, install, command = _official(instance)
        self.assertEqual(setup, ["source /opt/miniconda3/bin/activate", "cd /testbed"])
        self.assertEqual(install, ["python -m pip install --no-index --no-deps --no-build-isolation -e ."])
        self.assertEqual(command, "./tests/runtests.py --verbosity 2")
        self.assertEqual(test_directives("django/django", ["tests/a/b.py", "tests/data.json"]), ["a.b"])
        self.assertEqual(test_directives("psf/requests", ["tests/test_x.py"]), ["tests/test_x.py"])

    def test_reinstall_only_when_the_installed_project_would_not_see_the_change(self):
        editable, copied = ["python -m pip install -e ."], ["python -m pip install ."]
        self.assertFalse(needs_reinstall(["pkg/mod.py", "docs/x.rst"], editable))
        self.assertTrue(needs_reinstall(["pkg/_ext.pyx"], editable))
        self.assertTrue(needs_reinstall(["setup.cfg"], editable))
        self.assertTrue(needs_reinstall(["pkg/mod.py"], copied))
        self.assertFalse(needs_reinstall(["pkg/_ext.c"], []))

    def test_resume_replaces_only_the_retried_instance(self):
        path = Path(tempfile.mkdtemp()) / "t.jsonl"
        path.write_text(json.dumps({"instance_id": "a", "error": "x"}) + "\n" + json.dumps({"instance_id": "b"}) + "\n")
        replace_rows(path, "a", [{"instance_id": "a", "attempt": 1}])
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(rows, [{"instance_id": "b"}, {"instance_id": "a", "attempt": 1}])

    def test_predictions_carry_the_last_patch_forward_and_summary_relates_verdicts_to_resolution(self):
        out = Path(tempfile.mkdtemp())
        rows = [{"instance_id": "a", "attempt": 1, "patch": "p1", "final": False},
                {"instance_id": "a", "attempt": 2, "patch": "p2", "final": True, "retained": True},
                {"instance_id": "b", "attempt": 1, "patch": "q1", "final": True, "retained": False}]
        (out / "trajectories.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        write_predictions(out, 3, "pip-m")
        third = [json.loads(line) for line in (out / "predictions-attempt-3.jsonl").read_text().splitlines()]
        self.assertEqual([(p["instance_id"], p["model_patch"]) for p in third], [("a", "p2"), ("b", "q1")])
        self.assertEqual(third[0]["model_name_or_path"], "pip-m-attempt-3")

    def test_metrics_relate_verdicts_to_resolution_and_cost_to_success(self):
        usage = lambda premium: {"wall_seconds": 600, "by_role": {"doer": {"premium_requests": premium, "input_tokens": 10},
                                                                  "judge": {"premium_requests": 1, "input_tokens": 5}}}
        rows = [{"instance_id": "a", "attempt": 1, "reward": -1, "gate": "HARD_FAIL", "final": False},
                {"instance_id": "a", "attempt": 2, "reward": 0.1, "gate": None, "final": True, "retained": True,
                 "usage": usage(3)},
                {"instance_id": "b", "attempt": 1, "reward": -0.5, "gate": None, "final": True, "retained": False,
                 "usage": usage(1)},
                {"instance_id": "c", "attempt": 0, "error": "boom", "final": True, "retained": False}]
        result = metrics(rows, {"final": {"resolved": 1, "submitted": 3, "resolved_ids": ["a"]},
                                "attempt-1": {"resolved": 0, "submitted": 3, "resolved_ids": []}})
        self.assertEqual((result["instances"], result["errors"]), (3, 1))
        success = result["success"]
        self.assertAlmostEqual(success["retained_rate"], 1 / 3)
        self.assertEqual(success["resolve_rate"], {"final": 1 / 3, "attempt-1": 0.0})
        self.assertEqual(success["retained_vs_resolved"],
                         {"retained_resolved": 1, "retained_unresolved": 0, "fired_resolved": 0, "fired_unresolved": 2})
        self.assertEqual((success["precision_of_retained"], success["recall_of_retained"]), (1.0, 1.0))
        cost = result["cost"]
        self.assertEqual(cost["total"], {"premium_requests": 6, "input_tokens": 30})
        self.assertEqual(cost["per_resolved_instance"], {"premium_requests": 6.0, "input_tokens": 30.0})
        self.assertEqual(cost["share_by_role"], {"doer": 4 / 6, "judge": 2 / 6})
        self.assertEqual(cost["wall_minutes"]["mean"], 10)
        effort = result["effort"]
        self.assertEqual((effort["attempts_mean"], effort["final_attempt"], effort["retained_at_attempt"]),
                         (1.5, {"1": 1, "2": 1}, {"1": 0, "2": 1}))
        self.assertEqual(effort["gates_triggered"], {"HARD_FAIL": 1})

    def test_metrics_before_scoring_report_only_what_is_known(self):
        result = metrics([{"instance_id": "a", "attempt": 1, "reward": 0.2, "final": True, "retained": True}])
        self.assertEqual(result["success"], {"retained_rate": 1.0})
        self.assertIsNone(result["cost"]["wall_minutes"])


if __name__ == "__main__":
    unittest.main()
