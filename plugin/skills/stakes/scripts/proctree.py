"""Run a shell command and kill everything it started on timeout.

Killing only the shell is not enough: a check's children can hold its output pipe open or keep
running after it returns. On Windows the shell starts suspended and joins a job object before it
runs, so the job owns every descendant, even children whose parent has already exited (`taskkill
/T` cannot reach those); closing the job also ends any background process the check left behind.
On POSIX the command gets its own process group.
"""
from __future__ import annotations

import os
import signal
import subprocess

KILL_GRACE_S = 10

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x00000004
    _JOB_EXTENDED_LIMITS = 9
    _KILL_ON_JOB_CLOSE = 0x2000
    _PROCESS_ACCESS = 0x0800 | 0x0100 | 0x0001  # suspend/resume, set quota (join a job), terminate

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
    # Popen does not expose the suspended main thread; NtResumeProcess resumes the whole process
    # (the same call psutil uses for Process.resume).
    _ntdll = ctypes.WinDLL("ntdll")
    _ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)

    def _new_job():
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not _k32.SetInformationJobObject(job, _JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)):
            _k32.CloseHandle(job)
            return None
        return job

    def _contain(proc: subprocess.Popen):
        """Put the suspended shell in a kill-on-close job, then let it run. Returns the job, or None if
        the OS refused one (then timeouts fall back to taskkill)."""
        process = _k32.OpenProcess(_PROCESS_ACCESS, False, proc.pid)
        if not process:
            proc.kill()
            raise OSError(f"cannot open the check's process (error {ctypes.get_last_error()})")
        try:
            job = _new_job()
            if job and not _k32.AssignProcessToJobObject(job, process):
                _k32.CloseHandle(job)
                job = None
            if _ntdll.NtResumeProcess(process) != 0:
                if job:
                    _k32.CloseHandle(job)
                proc.kill()
                raise OSError("cannot resume the check's process")
            return job
        finally:
            _k32.CloseHandle(process)


def run(command: str, cwd: str, env: dict, timeout: float) -> tuple[int | None, str]:
    """Exit code and merged output. On timeout the whole tree is killed and the exit code is None."""
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | _CREATE_SUSPENDED} if os.name == "nt"
             else {"start_new_session": True})
    proc = subprocess.Popen(command, shell=True, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **group)
    job = _contain(proc) if os.name == "nt" else None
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
        # taskkill first, while the shell is alive to anchor the tree; it is all that works without a job
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        if job:
            _k32.TerminateJobObject(job, 1)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()
