import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "skills" / "stakes" / "scripts"))

import code_metrics  # noqa: E402

try:
    import lizard  # noqa: F401
    HAS_LIZARD = True
except ImportError:
    HAS_LIZARD = False

BRANCHY = "\n".join(["def busy(x):"] + [f"    if x == {i}:\n        return {i}" for i in range(12)]
                    + ["    return -1", ""])


class CodeMetricsTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)
        self.git("init", "-q")
        self.write("app.py", "def simple(x):\n    return x + 1\n\n\n" + BRANCHY)
        self.write("README.md", "docs\n")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def metric(self, *args):
        out = io.StringIO()
        os.chdir(self.repo)
        with contextlib.redirect_stdout(out):
            code = code_metrics.main(["--base", self.base, *args])
        lines = out.getvalue().strip().splitlines()
        return code, lines[-1], out.getvalue()

    def test_added_lines_include_edits_and_untracked_files_but_not_the_base(self):
        self.write("app.py", "def simple(x):\n    return x + 2\n\n\n" + BRANCHY)
        self.write("new/extra.py", "a = 1\nb = 2\n")
        os.chdir(self.repo)
        self.assertEqual(code_metrics.added_lines(self.base), {"app.py": {2}, "new/extra.py": {1, 2}})

    def test_diff_coverage_counts_only_changed_executable_lines_from_lcov_or_cobertura(self):
        self.write("app.py", "def simple(x):\n    y = x + 1\n    return y\n\n\n" + BRANCHY)
        self.write("lcov.info", "SF:app.py\nDA:1,1\nDA:2,4\nDA:3,0\nend_of_record\n")
        self.assertEqual(self.metric("diff-coverage", "--report", "lcov.info")[:2], (0, "50.0"))
        self.write("coverage.xml", '<coverage><packages><package><classes><class filename="src/app.py">'
                                   '<lines><line number="2" hits="1"/><line number="3" hits="2"/></lines>'
                                   '</class></classes></package></packages></coverage>')
        os.remove(self.repo / "lcov.info")
        self.assertEqual(self.metric("diff-coverage", "--report", "coverage.xml")[:2], (0, "100.0"))

    def test_todo_and_warnings_count_only_what_the_change_added(self):
        self.write("app.py", "def simple(x):\n    return x + 1  # TODO handle None\n\n\n" + BRANCHY)
        self.assertEqual(self.metric("todo")[:2], (0, "1.0"))
        lint = (f"import sys; print('app.py:2:5: W1 new problem'); print('app.py:6:1: W2 old problem'); "
                f"print(r'{self.repo / 'app.py'}(2,3): warning X')")
        code, value, _ = self.metric("warnings", "--", sys.executable, "-c", lint)
        self.assertEqual((code, value), (0, "2.0"))
        self.assertEqual(self.metric("warnings", "--", "no-such-linter-12345")[0], 2)

    def test_duplication_flags_a_copied_block_but_not_new_unique_code(self):
        block = "".join(f"    value_{i} = compute_{i}(data)\n" for i in range(10))
        self.write("one.py", "def first(data):\n" + block)
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.write("two.py", "def second(data):\n" + block + "    return unique_result(data)\n")
        self.assertEqual(self.metric("duplication")[:2], (0, "83.3"))
        self.write("two.py", "def second(data):\n    return unique_result(data)\n")
        self.assertEqual(self.metric("duplication")[:2], (0, "0.0"))

    @unittest.skipUnless(HAS_LIZARD, "needs lizard")
    def test_complexity_judges_functions_the_change_made_worse_not_untouched_legacy(self):
        self.write("app.py", "def simple(x):\n    return x + 2\n\n\n" + BRANCHY)
        self.assertEqual(self.metric("complexity")[:2], (0, "1.0"))
        self.write("app.py", "def simple(x):\n    if x:\n        return 1\n    return x + 1\n\n\n" + BRANCHY)
        self.assertEqual(self.metric("complexity")[:2], (0, "2.0"))
        self.write("app.py", "def simple(x):\n    return x + 1\n\n\n"
                   + BRANCHY.replace("return -1", "if x == 99:\n        return 99\n    return -1"))
        self.assertEqual(self.metric("complexity")[:2], (0, "14.0"))

    def test_missing_base_is_reported_not_guessed(self):
        os.chdir(self.repo)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("STAKES_BASE", None)
            self.assertEqual(code_metrics.main(["todo"]), 2)
        self.assertIn("no base commit", out.getvalue())


if __name__ == "__main__":
    unittest.main()
