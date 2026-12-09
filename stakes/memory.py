"""Knowledge and lessons kept across challenges: a directory of Markdown files read by progressive
disclosure, so a reader (LLM or person) opens only what the task at hand needs.

  MEMORY.md     Level 1 index, always loaded: standing, every topic with a one-line description
                and link, and the lesson topics each role owns. Generated on save; never parsed.
  <topic>.md    Level 2, opened when relevant. `design` and `planning`: knowledge the doer noted.
                One file per rubric criterion: lessons from misses, i.e. issues the evaluator found
                that the submission did not disclose. Reviewers are briefed with their criteria's
                most recently seen lessons.
  projects/<project>.md
                Level 2, facts about one project (topic `project`), loaded only when working on it.
                Without a project key, `project.md` at the top level holds them instead.
  log.md        Level 3, one line per challenge. Audit trail; never loaded into prompts.

Entries record facts (last seen, times seen), not importance weights: what matters depends on the
task, and the reader judges that. Nothing learned is ever dropped: files keep every entry, most
recently seen first.
"""
import os
import re
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator, Optional, Sequence, Union

from .domain import KNOWLEDGE_TOPICS, Note, Outcome, one_line
from .roles import Role
from .rubric import Rubric

BRIEF_LIMIT = 20  # lessons per criterion put on a reviewer's checklist; the rest stay on file
LOCK_TIMEOUT_S = 30.0
INDEX, LOG, PROJECTS = "MEMORY.md", "log.md", "projects"

# Fields first, free text last, so the text can contain anything.
_ENTRY = re.compile(r"^- \[last #(\d+), (\d+)x\] (\S.*)$")
_LOG = re.compile(r"^- (#(\d+) (RETAINED|TERMINATED) \| .*)$")
_TOPIC = re.compile(r"^[a-z][a-z0-9_]*$")  # same shape as criterion ids; other files are not ours


@dataclass(frozen=True)
class Entry:
    text: str
    last_seen: int  # challenge number, links to log.md
    times: int


class Memory:
    def __init__(self, project: Optional[str] = None) -> None:
        """`project`: a stable key for the project being worked on (e.g. 'django/django'), so facts about
        one project are kept apart from every other's."""
        self.topics: dict[str, list[Entry]] = {}  # most recently seen first
        self.log: list[str] = []
        self.project = project

    @property
    def retained(self) -> int:
        return sum(" RETAINED " in line for line in self.log)

    def brief(self, team: Sequence[Role]) -> tuple[Role, ...]:
        """Append to each role's checklist the lessons for the criteria it owns."""
        return tuple(replace(role, checklist=tuple(dict.fromkeys([
            *role.checklist,
            *(entry.text for criterion in sorted(role.owns)
              for entry in self.topics.get(criterion, ())[:BRIEF_LIMIT])])))
            for role in team)

    def record(self, task: str, outcome: Outcome, notes: Sequence[Note] = ()) -> None:
        """`notes`: knowledge learned beyond the submissions' own, e.g. the doer's reflection on the
        challenge."""
        now = len(self.log) + 1
        # A lesson is a true blind spot: found by the evaluator, not disclosed in that submission.
        # Known-but-unfixed issues are a prioritization problem the learner already handles.
        missed: dict[tuple[str, str], str] = {}
        for record in outcome.history:
            for finding in record.scorecard.undisclosed:
                missed.setdefault(finding.identity, one_line(finding.summary))
        noted = {(note.topic, one_line(note.text)): None
                 for note in [*(n for record in outcome.history for n in record.submission.artifact.notes), *notes]}
        for topic, text in [*((criterion, text) for (criterion, _), text in missed.items()), *noted]:
            self._remember(topic, text, now)
        verdict = "RETAINED" if outcome.retained else "TERMINATED"
        self.log.append(f"#{now} {verdict} | final reward {outcome.final_reward:+.0f} | overall "
                        f"{outcome.history[-1].scorecard.overall:.2f} | missed {len(missed)} | "
                        f"{one_line(task) or 'unnamed task'}")

    def _remember(self, topic: str, text: str, now: int) -> None:
        entries = self.topics.get(topic, [])
        previous = next((entry for entry in entries if entry.text == text), None)
        if previous and previous.last_seen == now:
            return
        latest = Entry(text, now, previous.times + 1 if previous else 1)
        self.topics[topic] = [latest, *(e for e in entries if e is not previous)]

    def index_markdown(self, rubric: Rubric, team: Sequence[Role]) -> str:
        lines = ["# Memory", "",
                 "Read this index first. Open a topic file only when it is relevant to the task at hand.",
                 "", "## Standing", "",
                 f"- {len(self.log)} challenges: {self.retained} retained, {len(self.log) - self.retained} terminated"]
        if self.log:
            lines.append(f"- Latest: {self.log[-1]}")
        lines += ["", "## Knowledge", "", "| Topic | Entries | About |", "|---|---|---|"]
        lines += [f"| {self._link(topic)} | {len(self.topics.get(topic, ()))} | "
                  f"{about}{f' ({self.project})' if topic == 'project' and self.project else ''} |"
                  for topic, about in KNOWLEDGE_TOPICS.items()]
        lessons = [topic for topic in self.topics if topic not in KNOWLEDGE_TOPICS]
        lines += ["", "## Lessons from misses", "",
                  "Issues the evaluator found that were not disclosed, by rubric criterion.", ""]
        if lessons:
            labels = {c.id: c.label for c in rubric.criteria}
            lines += ["| Criterion | Entries | About |", "|---|---|---|"]
            lines += [f"| {self._link(topic)} | {len(self.topics[topic])} | {labels.get(topic, 'not in the current rubric')} |"
                      for topic in sorted(lessons)]
        else:
            lines.append("None yet.")
        lines += ["", "## Roles", "", "| Role | Lessons it owns |", "|---|---|"]
        for role in team:
            links = [self._link(criterion) for criterion in sorted(role.owns) if criterion in self.topics]
            lines.append(f"| {role.name} | {', '.join(links) or '-'} |")
        lines += ["", f"Full history: [{LOG}]({LOG})"]
        return "\n".join(lines) + "\n"

    def path(self, topic: str) -> str:
        """Where a topic is kept, relative to the memory directory."""
        if topic == "project" and self.project:
            return f"{PROJECTS}/{re.sub(r'[^a-z0-9]+', '_', self.project.lower()).strip('_')}.md"
        return f"{topic}.md"

    def _link(self, topic: str) -> str:
        return f"[{topic}]({self.path(topic)})"

    @classmethod
    def load(cls, directory: Union[str, Path], project: Optional[str] = None) -> "Memory":
        memory, directory = cls(project), Path(directory)
        if not directory.is_dir():
            return memory
        files = {path: path.stem for path in sorted(directory.glob("*.md"))
                 if path.name != INDEX and _TOPIC.match(path.stem) and not (project and path.stem == "project")}
        if project:
            files[directory / memory.path("project")] = "project"
        for path, topic in files.items():
            if not path.is_file():
                continue
            is_log = path == directory / LOG
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                line = line.rstrip()
                # Strict: every list line is an entry; nothing is silently dropped.
                if not line or line.startswith(("# ", "<!--")):
                    continue
                if is_log and (match := _LOG.match(line)):
                    memory.log.append(match[1])
                elif not is_log and (match := _ENTRY.match(line)):
                    memory.topics.setdefault(topic, []).append(Entry(match[3], int(match[1]), int(match[2])))
                else:
                    expected = "- #N RETAINED|TERMINATED | ..." if is_log else "- [last #N, Nx] text"
                    raise ValueError(f"{path.name} line {number}: expected '{expected}', got {line!r}")
        memory._validate()
        return memory

    def _validate(self) -> None:
        """Hand-edited or damaged memory is rejected, not silently compounded."""
        numbers = [int(_LOG.match(f"- {line}")[2]) for line in self.log]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"{LOG}: challenges must be numbered #1..#{len(numbers)} in order, got {numbers}")
        for topic, entries in self.topics.items():
            texts = [entry.text for entry in entries]
            if len(texts) != len(set(texts)):
                raise ValueError(f"{self.path(topic)}: each entry text once")
            for entry in entries:
                if entry.times < 1 or not 1 <= entry.last_seen <= len(self.log):
                    raise ValueError(f"{self.path(topic)}: entry {entry.text!r} must be seen at least once, last in a "
                                     f"challenge in {LOG} (#1..#{len(self.log)})")

    def save(self, directory: Union[str, Path], rubric: Rubric, team: Sequence[Role]) -> None:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        # The log is the commit record, so it goes first: a crash part-way can lose some lessons of the
        # challenge being saved, but never leaves lessons pointing at a challenge the log doesn't have.
        _write(directory / LOG, "\n".join(["# Challenge log", "", *(f"- {line}" for line in self.log)]) + "\n")
        for topic, entries in self.topics.items():
            path = directory / self.path(topic)
            path.parent.mkdir(exist_ok=True)
            _write(path, "\n".join([
                f"# {topic}{f': {self.project}' if path.parent.name == PROJECTS else ''}", "",
                "<!-- One entry per line: - [last #challenge, Nx] text. Most recently seen first; "
                "every entry is kept. -->", "",
                *(f"- [last #{e.last_seen}, {e.times}x] {e.text}" for e in entries)]) + "\n")
        _write(directory / INDEX, self.index_markdown(rubric, team))  # last, so it never links to missing files

    @classmethod
    def commit(cls, directory: Union[str, Path], rubric: Rubric, team: Sequence[Role], task: str,
               outcome: Outcome, *, project: Optional[str] = None, notes: Sequence[Note] = ()) -> None:
        """Merge one finished challenge into memory. Reload under a lock so concurrent agents sharing
        the directory never overwrite each other's lessons."""
        with _locked(Path(directory)):
            memory = cls.load(directory, project)
            memory.record(task, outcome, notes)
            memory.save(directory, rubric, team)


def _write(path: Path, text: str) -> None:
    # Write-then-rename so a crash mid-write never corrupts accumulated memory.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@contextmanager
def _locked(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".lock"
    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                raise TimeoutError(f"memory lock {lock} held for over {LOCK_TIMEOUT_S}s; "
                                   "delete it if no other agent is running") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)
