"""Where the evaluator runs code the doer wrote (its tests).

That code is untrusted: a doer under pressure might, deliberately or not, write tests that read
secrets, call the network, or tamper with the evaluator. `ContainerSandbox` is the default for real
doers. `TrustedHost` exists only for code you already trust (unit tests, scripted demos) and says so
in its name. Neither is chosen silently: every check that executes code requires one explicitly.
"""
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import NamedTuple, Optional, Protocol, Sequence

from ..domain import one_line


class Completed(NamedTuple):
    returncode: int
    output: str


class Sandbox(Protocol):
    def run(self, command: Sequence[str], workspace: Path, timeout_s: float) -> Completed:
        """Run command with workspace as its working directory, never modifying workspace itself."""


class ContainerSandbox:
    """A throwaway container per run: no network, read-only root filesystem and project mount, all
    Linux capabilities dropped, no privilege escalation, an unprivileged user, and CPU, memory and
    process limits. Needs Docker or Podman. If the container can't start, the run raises and the
    evaluator scores the criterion as failed (fail closed). Pin `image` by digest in production."""

    def __init__(self, image: str = "python:3.12-slim", runtime: str = "docker", *,
                 memory: str = "2g", cpus: float = 2.0, max_processes: int = 256) -> None:
        self._image = image
        self._runtime = runtime
        # Applied to every container a sandbox of this family starts, whatever else it needs.
        self._isolation = ("--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                           "--memory", memory, "--cpus", str(cpus), "--pids-limit", str(max_processes))
        self._reachable = False

    def command(self, name: str, workspace: Path, command: Sequence[str]) -> list[str]:
        source = str(Path(workspace).resolve())
        if "," in source:
            raise ValueError(f"workspace path must not contain ',' (it would break --mount): {source}")
        return [self._runtime, "run", "--rm", "--name", name, *self._isolation,
                "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m", "--user", "65534:65534",
                "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
                "--mount", f"type=bind,src={source},dst=/work,readonly", "--workdir", "/work",
                self._image, *command]

    def run(self, command: Sequence[str], workspace: Path, timeout_s: float) -> Completed:
        return self._execute(lambda name: self.command(name, workspace, command), timeout_s)

    def _execute(self, argv, timeout_s: float, stdin: Optional[str] = None) -> Completed:
        """Run the container that `argv(name)` describes, removing it if it outlives the timeout."""
        self._ensure_reachable()
        name = f"pip-eval-{uuid.uuid4().hex}"
        try:
            # Bytes, not text mode: on Windows, text mode would turn stdin's "\n" into "\r\n" (breaking patches).
            process = subprocess.run(argv(name), input=None if stdin is None else stdin.encode("utf-8", "surrogateescape"),
                                     capture_output=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            # Killing the client leaves the container running; remove it explicitly.
            subprocess.run([self._runtime, "rm", "-f", name], capture_output=True, timeout=60)
            raise
        stdout, stderr = (stream.decode("utf-8", "replace").replace("\r\n", "\n")
                          for stream in (process.stdout, process.stderr))
        if process.returncode == 125:  # the runtime itself failed (e.g. image missing), not the tests
            raise RuntimeError(f"{self._runtime} could not start the sandbox: {one_line(stderr[-400:])}")
        return Completed(process.returncode, stdout + stderr)

    def _ensure_reachable(self) -> None:
        """A stopped daemon makes `docker run` exit 1, indistinguishable from failing tests, so check first."""
        if self._reachable:
            return
        if shutil.which(self._runtime) is None:
            raise RuntimeError(f"container runtime {self._runtime!r} not found; refusing to run untrusted code")
        probe = subprocess.run([self._runtime, "version"], capture_output=True, text=True, timeout=60)
        if probe.returncode != 0:
            raise RuntimeError(f"container runtime {self._runtime!r} is not running; refusing to run untrusted "
                               f"code: {one_line(probe.stderr[-400:])}")
        self._reachable = True


class TrustedHost:
    """Runs directly on this machine with the evaluator's privileges. This is NOT isolation: use it
    only when the code under test is trusted. It runs in a scratch copy, so a run can't change the
    workspace being evaluated."""

    def run(self, command: Sequence[str], workspace: Path, timeout_s: float) -> Completed:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            copy = Path(scratch) / "work"
            shutil.copytree(workspace, copy, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            process = subprocess.run(command, cwd=copy, capture_output=True, text=True, timeout=timeout_s)
        return Completed(process.returncode, process.stdout + process.stderr)
