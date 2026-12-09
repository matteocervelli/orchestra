"""Linux descendant tracking in a dedicated worker, never a security sandbox.

Only the worker entrypoint may enable this. The single worker starts one
provider root and does not spawn other children until direct wait and drain
finish. Jobs delegated to pre-existing external daemons are outside this proof.
"""

from __future__ import annotations

import ctypes
import errno
import os
import re
import signal
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path


def parse_start_time(stat: str, pid: int) -> str:
    """Read Linux stat field22 after comm, which may contain spaces and ')'."""
    if type(pid) is not int or pid <= 0 or not stat.startswith(f"{pid} ("):
        raise ValueError("invalid worker stat PID")
    _comm, separator, rest = stat.rpartition(")")
    fields = rest.split()
    # rest starts at field3 (state), making field22 its zero-based item19.
    if (
        not separator
        or len(fields) <= 19
        or len(fields[0]) != 1
        or not fields[0].isalpha()
        or re.fullmatch(r"[0-9]+", fields[19]) is None
    ):
        raise ValueError("invalid worker stat start_time")
    return fields[19]


def worker_identity() -> dict[str, object]:
    """Dashboard-compatible identity of this worker, never its provider child."""
    pid = os.getpid()
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    return {"pid": pid, "start_time": parse_start_time(stat, pid)}


@dataclass(frozen=True)
class DescendantProof:
    empty: bool
    reason: str


def _worker_invariants(*, no_children: bool = False) -> str | None:
    if sys.platform != "linux":
        return "Linux subreaper unavailable"
    if threading.current_thread() is not threading.main_thread():
        return "worker is not the main thread"
    try:
        tasks = list(Path("/proc/self/task").iterdir())
        if threading.active_count() != 1 or len(tasks) != 1:
            return "worker is not single-threaded"
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
            return "SIGCHLD does not have normal default semantics"
        if no_children and (tasks[0] / "children").read_text().strip():
            return "worker has children before its sole provider root"
    except OSError:
        return "worker process invariants unavailable"
    return None


def _set_subreaper() -> None:
    # Reinstall SIG_DFL to clear inherited nonstandard sigaction flags; never
    # SIG_IGN/SA_NOCLDWAIT. This is executed only in the dedicated worker.
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.restype = ctypes.c_int
    prctl.argtypes = [ctypes.c_int]
    zero = ctypes.c_ulong(0)
    if prctl(36, ctypes.c_ulong(1), zero, zero, zero) != 0:
        raise OSError(ctypes.get_errno(), "PR_SET_CHILD_SUBREAPER unavailable")
    enabled = ctypes.c_int()
    if prctl(37, ctypes.byref(enabled), zero, zero, zero) != 0 or enabled.value != 1:
        raise OSError(ctypes.get_errno(), "PR_GET_CHILD_SUBREAPER unverified")


@dataclass(frozen=True)
class Supervision:
    owner_pid: int
    enabled: bool
    reason: str

    def finish(self) -> DescendantProof:
        if not self.enabled:
            return DescendantProof(False, self.reason)
        if os.getpid() != self.owner_pid:
            return DescendantProof(False, "subreaper belongs to another worker")
        reason = _worker_invariants()
        if reason is not None:
            return DescendantProof(False, reason)
        return drain_children()


def enable_worker_supervision(*, dedicated_worker: bool) -> Supervision:
    pid = os.getpid()
    if not dedicated_worker:
        return Supervision(pid, False, "not a dedicated worker entrypoint")
    reason = _worker_invariants(no_children=True)
    if reason is not None:
        return Supervision(pid, False, reason)
    try:
        _set_subreaper()
    except (OSError, AttributeError, ValueError) as exc:
        return Supervision(pid, False, f"subreaper setup unavailable: {exc}")
    return Supervision(pid, True, "verified Linux worker-local subreaper")


def drain_children(*, grace: float = 2) -> DescendantProof:
    """After direct wait, only ECHILD proves absence; never kill descendants."""
    deadline = time.monotonic() + min(max(grace, 0), 2)
    first = True
    while first or time.monotonic() < deadline:
        first = False
        try:
            pid, _status = os.waitpid(-1, os.WNOHANG)
        except OSError as exc:
            if exc.errno == errno.ECHILD:
                return DescendantProof(
                    True, "ECHILD after direct wait and adopted drain"
                )
            if exc.errno == errno.EINTR:
                continue
            return DescendantProof(
                False, f"descendant wait unavailable: errno={exc.errno}"
            )
        if pid == 0:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.02, remaining))
        elif pid < 0:
            return DescendantProof(False, "invalid descendant wait result")
    return DescendantProof(False, "descendants live or unproven after bounded grace")
