"""Run a shell command and kill everything it started on timeout.

Killing only the shell is not enough: a check's children can hold its output pipe open or keep
running after it returns. On Windows a job object owns the whole tree, even children whose parent
has already exited (`taskkill /T` cannot reach those); closing the job also ends any background
process the check left behind. On POSIX the command gets its own process group.
"""
from __future__ import annotations

import os
import signal
import subprocess

KILL_GRACE_S = 10

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _JOB_EXTENDED_LIMITS = 9
    _KILL_ON_JOB_CLOSE = 0x2000
    _PROCESS_SET_QUOTA_AND_TERMINATE = 0x0101

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)

    def _job_for(pid: int):
        """A kill-on-close job holding the process, or None if the OS refuses (then taskkill is used)."""
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        process = _k32.OpenProcess(_PROCESS_SET_QUOTA_AND_TERMINATE, False, pid)
        ok = bool(process) and _k32.SetInformationJobObject(
            job, _JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)) \
            and _k32.AssignProcessToJobObject(job, process)
        if process:
            _k32.CloseHandle(process)
        if not ok:
            _k32.CloseHandle(job)
            return None
        return job


def run(command: str, cwd: str, env: dict, timeout: float) -> tuple[int | None, str]:
    """Exit code and merged output. On timeout the whole tree is killed and the exit code is None."""
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    proc = subprocess.Popen(command, shell=True, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **group)
    job = _job_for(proc.pid) if os.name == "nt" else None
    try:
        try:
            output, _ = proc.communicate(timeout=timeout)
            return proc.returncode, output
        except subprocess.TimeoutExpired:
            _kill_tree(proc, job)
            try:
                output, _ = proc.communicate(timeout=KILL_GRACE_S)
            except subprocess.TimeoutExpired:
                output = ""
            return None, output or ""
    finally:
        if job:
            _k32.CloseHandle(job)  # kill-on-close: nothing the check started outlives it


def _kill_tree(proc: subprocess.Popen, job) -> None:
    if os.name == "nt":
        if job:
            _k32.TerminateJobObject(job, 1)
        # also covers a child started in the instant before the shell joined the job
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()
