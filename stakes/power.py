"""Keep the machine awake during long runs: a run that sleeps mid-call times out and its results are lost."""
import contextlib
import sys
from typing import Iterator

_ES_CONTINUOUS, _ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


@contextlib.contextmanager
def stay_awake() -> Iterator[None]:
    """Blocks idle sleep on Windows while the block runs (the display may still turn off). It cannot stop
    a user-initiated sleep or a closed lid. No-op elsewhere."""
    if sys.platform != "win32":
        yield
        return
    import ctypes
    kernel32 = ctypes.windll.kernel32
    kernel32.SetThreadExecutionState(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
    try:
        yield
    finally:
        kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
