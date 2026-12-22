"""Quality metrics for a code change, measured against the run's base commit, for level M criteria.

Usage (run in the worktree; the base is $STAKES_BASE, set by Stakes for every check, or --base):
    python code_metrics.py diff-coverage --report coverage.xml [--report lcov.info ...]
    python code_metrics.py complexity
    python code_metrics.py duplication [--min-lines 10]
    python code_metrics.py todo
    python code_metrics.py warnings -- <linter command and arguments>

Metrics:
    diff-coverage  % of changed executable lines that the tests ran (Cobertura XML or LCOV reports;
                   produce the report in the same check, before this command). 100 when the change
                   adds no executable lines. Files missing from every report are listed, not counted.
    complexity     highest cyclomatic complexity among functions the change added or made more
                   complex (needs `pip install lizard`); 1 when none
    duplication    % of added code lines inside a block of --min-lines or more lines that also
                   appears elsewhere in the repository or the change
    todo           added lines with TODO, FIXME, HACK or XXX
    warnings       diagnostics the linter reports on added lines (path:line or path(line,col) output);
                   the linter's own exit code is ignored, but a missing linter is an error

Each prints its details, then the value alone on the last line, and exits 0; exit 2 means the
metric could not be measured. Only the change is measured, so a messy codebase is not held
against a clean change.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
TODO = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b")
DIAGNOSTIC = re.compile(r"(?P<path>[^\s:\"'()<>|]+\.[A-Za-z0-9]+)(?::(?P<a>\d+)|\((?P<b>\d+)[,)])")
SIGNIFICANT = re.compile(r"[A-Za-z0-9]")
MAX_FILE_BYTES = 1_000_000


class MetricError(Exception):
    pass


def git(*args: str) -> str:
    done = subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise MetricError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def added_lines(base: str) -> dict[str, set[int]]:
    """Repository-relative path -> line numbers added since `base`, including untracked files."""
    result: dict[str, set[int]] = {}
    path = None
    line = 0
    for raw in git("diff", "-U0", "--no-color", "--no-renames", "--no-ext-diff", base, "--").splitlines():
        if raw.startswith("+++ "):
            target = raw[4:]
            path = None if target == "/dev/null" else target[2:] if target.startswith("b/") else target
            if path:
                result.setdefault(path, set())
            continue
        hunk = HUNK.match(raw)
        if hunk:
            line = int(hunk.group(1))
            continue
        if path and raw.startswith("+"):
            result[path].add(line)
            line += 1
    for untracked in git("ls-files", "--others", "--exclude-standard").splitlines():
        text = read(untracked)
        if text is not None:
            result[untracked] = set(range(1, len(text.splitlines()) + 1))
    return {p: lines for p, lines in result.items() if lines}


def read(path: str) -> str | None:
    file = Path(path)
    try:
        if not file.is_file() or file.stat().st_size > MAX_FILE_BYTES:
            return None
        data = file.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def same_file(a: str, b: str) -> bool:
    """Report and diff paths often differ by a source root, so match on the trailing path segments."""
    a, b = a.replace("\\", "/").lstrip("./").lower(), b.replace("\\", "/").lstrip("./").lower()
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def coverage_reports(paths: list[str]) -> dict[str, dict[int, int]]:
    """path -> {line: hits} from Cobertura XML or LCOV reports."""
    lines: dict[str, dict[int, int]] = {}
    for report in paths:
        text = read(report)
        if text is None:
            raise MetricError(f"cannot read coverage report {report}; generate it earlier in the same check")
        if text.lstrip().startswith("<"):
            for cls in ET.fromstring(text).iter("class"):
                hits = lines.setdefault(cls.get("filename", ""), {})
                for item in cls.iter("line"):
                    number = int(item.get("number", 0))
                    hits[number] = max(hits.get(number, 0), int(item.get("hits", 0)))
        else:
            current = None
            for raw in text.splitlines():
                if raw.startswith("SF:"):
                    current = lines.setdefault(raw[3:].strip(), {})
                elif raw.startswith("DA:") and current is not None:
                    number, hit = raw[3:].split(",")[:2]
                    current[int(number)] = max(current.get(int(number), 0), int(float(hit)))
                elif raw.startswith("end_of_record"):
                    current = None
    return lines


def diff_coverage(base: str, reports: list[str]) -> float:
    report = coverage_reports(reports)
    executable = covered = 0
    unmeasured = []
    for path, added in sorted(added_lines(base).items()):
        match = next((hits for name, hits in report.items() if name and same_file(name, path)), None)
        if match is None:
            unmeasured.append(path)
            continue
        measured = [n for n in added if n in match]
        executable += len(measured)
        covered += sum(1 for n in measured if match[n] > 0)
        print(f"{path}: {sum(1 for n in measured if match[n] > 0)}/{len(measured)} changed executable lines run")
    if unmeasured:
        print("not in any coverage report (not counted): " + ", ".join(unmeasured))
    return round(100.0 * covered / executable, 1) if executable else 100.0


def complexity(base: str) -> float:
    try:
        from lizard import analyze_file
    except ImportError as exc:
        raise MetricError("the complexity metric needs lizard: pip install lizard") from exc
    worst = 1
    for path, added in sorted(added_lines(base).items()):
        text = read(path)
        if text is None:
            continue
        new = analyze_file.analyze_source_code(path, text).function_list
        if not new:
            continue
        try:
            old_text = git("show", f"{base}:{path}")
        except MetricError:
            old_text = ""
        old = {f.long_name: f.cyclomatic_complexity
               for f in analyze_file.analyze_source_code(path, old_text).function_list} if old_text else {}
        for f in new:
            if not any(f.start_line <= n <= f.end_line for n in added):
                continue
            before = old.get(f.long_name)
            if before is None or f.cyclomatic_complexity > before:
                print(f"{path}:{f.start_line} {f.name}: complexity {before if before is not None else 'new'} "
                      f"-> {f.cyclomatic_complexity}")
                worst = max(worst, f.cyclomatic_complexity)
    return float(worst)


def normalized(line: str) -> str:
    return " ".join(line.split())


def duplication(base: str, min_lines: int) -> float:
    changed = added_lines(base)
    extensions = {Path(p).suffix.lower() for p in changed if Path(p).suffix}
    files = {p for p in git("ls-files").splitlines() if Path(p).suffix.lower() in extensions} | set(changed)
    windows: dict[str, list[tuple[str, int]]] = {}
    numbered: dict[str, list[tuple[int, str]]] = {}
    for path in sorted(files):
        text = read(path)
        if text is None:
            continue
        rows = [(i, normalized(line)) for i, line in enumerate(text.splitlines(), 1)
                if len(SIGNIFICANT.findall(line)) >= 3]
        numbered[path] = rows
        for start in range(len(rows) - min_lines + 1):
            key = hashlib.sha1("\n".join(r[1] for r in rows[start:start + min_lines]).encode()).hexdigest()
            windows.setdefault(key, []).append((path, start))
    duplicated: dict[str, set[int]] = {}
    total = 0
    for path, added in changed.items():
        rows = numbered.get(path, [])
        significant = {n for n, _ in rows if n in added}
        total += len(significant)
        for start in range(len(rows) - min_lines + 1):
            block = rows[start:start + min_lines]
            lines = {n for n, _ in block}
            if not lines & significant:
                continue
            key = hashlib.sha1("\n".join(r[1] for r in block).encode()).hexdigest()
            others = [(p, s) for p, s in windows.get(key, []) if p != path or abs(s - start) >= min_lines]
            if others:
                duplicated.setdefault(path, set()).update(lines & significant)
                print(f"{path}:{block[0][0]} repeats {others[0][0]}:{numbered[others[0][0]][others[0][1]][0]}")
    count = sum(len(v) for v in duplicated.values())
    print(f"{count} of {total} added code lines are in duplicated blocks of {min_lines}+ lines")
    return round(100.0 * count / total, 1) if total else 0.0


def todo(base: str) -> float:
    count = 0
    for path, added in sorted(added_lines(base).items()):
        text = read(path)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if number in added and TODO.search(line):
                print(f"{path}:{number}: {line.strip()[:120]}")
                count += 1
    return float(count)


def warnings(base: str, command: list[str]) -> float:
    if not command:
        raise MetricError("give the linter command after --")
    program = shutil.which(command[0])
    if program is None:
        raise MetricError(f"linter not found: {command[0]}")
    done = subprocess.run([program, *command[1:]], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    changed = added_lines(base)
    root = Path.cwd().resolve()
    found = set()
    for line in (done.stdout + "\n" + done.stderr).splitlines():
        for match in DIAGNOSTIC.finditer(line):
            name = match.group("path")
            try:
                name = str(Path(name).resolve().relative_to(root)) if Path(name).is_absolute() else name
            except ValueError:
                continue
            number = int(match.group("a") or match.group("b"))
            if any(same_file(name, path) and number in added for path, added in changed.items()):
                found.add(line.strip())
                break
    for line in sorted(found):
        print(line[:200])
    return float(len(found))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    parser = argparse.ArgumentParser(description="Quality metrics for a code change against its base commit.")
    parser.add_argument("metric", choices=("diff-coverage", "complexity", "duplication", "todo", "warnings"))
    parser.add_argument("--base", default=os.environ.get("STAKES_BASE"),
                        help="commit to compare against (default: $STAKES_BASE)")
    parser.add_argument("--report", action="append", default=[], help="coverage report (Cobertura XML or LCOV)")
    parser.add_argument("--min-lines", type=int, default=10, help="smallest duplicated block, in code lines")
    args = parser.parse_args(argv)
    reports = [str(Path(r).resolve()) for r in args.report]
    try:
        if not args.base:
            raise MetricError("no base commit: set STAKES_BASE or pass --base")
        os.chdir(git("rev-parse", "--show-toplevel").strip())
        git("rev-parse", "--verify", f"{args.base}^{{commit}}")
        if args.metric == "diff-coverage":
            if not reports:
                raise MetricError("diff-coverage needs --report")
            value = diff_coverage(args.base, reports)
        elif args.metric == "complexity":
            value = complexity(args.base)
        elif args.metric == "duplication":
            if args.min_lines < 2:
                raise MetricError("--min-lines must be at least 2")
            value = duplication(args.base, args.min_lines)
        elif args.metric == "todo":
            value = todo(args.base)
        else:
            value = warnings(args.base, command)
    except (MetricError, ET.ParseError, ValueError) as exc:
        print(f"code_metrics: {exc}")
        return 2
    sys.stdout.flush()
    print(value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
