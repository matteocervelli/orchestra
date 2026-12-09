from __future__ import annotations

import errno
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from orchestra import child_supervision as supervision


@pytest.fixture(autouse=True)
def never_enable_subreaper_in_pytest(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden() -> None:
        pytest.fail("subreaper setup attempted in pytest process")

    monkeypatch.setattr(supervision, "_set_subreaper", forbidden)


def test_non_worker_never_enables_subreaper() -> None:
    proof = supervision.enable_worker_supervision(dedicated_worker=False).finish()
    assert not proof.empty
    assert "dedicated" in proof.reason


def test_setup_failure_is_uncertain_not_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> None:
        raise OSError("synthetic unavailable prctl")

    monkeypatch.setattr(supervision, "_worker_invariants", lambda **kw: None)
    monkeypatch.setattr(supervision, "_set_subreaper", unavailable)
    proof = supervision.enable_worker_supervision(dedicated_worker=True).finish()
    assert not proof.empty
    assert "unavailable" in proof.reason


def test_eintr_retries_and_only_echild_proves_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results: list[tuple[int, int] | OSError] = [
        InterruptedError(errno.EINTR, "synthetic"),
        (42, 0),
        ChildProcessError(errno.ECHILD, "synthetic"),
    ]

    def waitpid(pid: int, flags: int) -> tuple[int, int]:
        assert pid == -1 and flags == os.WNOHANG
        result = results.pop(0)
        if isinstance(result, OSError):
            raise result
        return result

    monkeypatch.setattr(os, "waitpid", waitpid)
    proof = supervision.drain_children()
    assert proof.empty and not results
    assert "ECHILD" in proof.reason


def test_wnohang_zero_is_live_and_bound_expires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "waitpid", lambda pid, flags: (0, 0))
    proof = supervision.drain_children(grace=0)
    assert not proof.empty
    assert "live" in proof.reason


def test_unknown_wait_error_is_not_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_wait(pid: int, flags: int) -> tuple[int, int]:
        raise OSError(errno.EINVAL, "synthetic unknown")

    monkeypatch.setattr(os, "waitpid", fail_wait)
    assert not supervision.drain_children().empty


@pytest.mark.parametrize(
    "condition,reason",
    [
        ("ignored", "SIGCHLD"),
        ("thread", "main thread"),
        ("threads", "single-threaded"),
        ("native-threads", "single-threaded"),
        ("children", "children before"),
        ("unavailable", "unavailable"),
    ],
)
def test_worker_invariants_reject_unknown_waiter_and_process_state(
    monkeypatch: pytest.MonkeyPatch,
    condition: str,
    reason: str,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        threading, "active_count", lambda: 2 if condition == "threads" else 1
    )
    if condition == "thread":
        monkeypatch.setattr(threading, "current_thread", lambda: object())
    monkeypatch.setattr(
        signal,
        "getsignal",
        lambda sig: (signal.SIG_IGN if condition == "ignored" else signal.SIG_DFL),
    )
    monkeypatch.setattr(
        Path,
        "iterdir",
        lambda path: iter(
            [Path("/synthetic-task")] * (2 if condition == "native-threads" else 1)
        ),
    )

    def children(path: Path) -> str:
        if condition == "unavailable":
            raise OSError("synthetic proc unavailable")
        return "123" if condition == "children" else ""

    monkeypatch.setattr(Path, "read_text", children)
    assert reason in str(supervision._worker_invariants(no_children=True))


# This code runs only in a NEW disposable Python worker. No subreaper operation
# occurs in pytest. Its only subprocess is this bounded synthetic provider tree.
LINUX_WORKER = """
import json, os, subprocess, sys, time
from orchestra.child_supervision import enable_worker_supervision
guard = enable_worker_supervision(dedicated_worker=True)
provider = sys.argv[1]
started = time.monotonic()
child = subprocess.Popen([sys.executable, '-c', provider],
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    start_new_session=True)
direct_exit = child.wait()
proof = guard.finish()
elapsed = time.monotonic() - started
# A bounded live fixture exits by itself. Drain its remainder inside this same
# worker before exiting; never kill children or leave fixture orphans behind.
if not proof.empty:
    guard.finish()
print(json.dumps(dict(empty=proof.empty, reason=proof.reason,
    direct_exit=direct_exit, elapsed=elapsed)))
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux subreaper proof")
@pytest.mark.parametrize("exit_code", [0, 7])
def test_real_dedicated_worker_proves_empty_after_direct_wait(exit_code: int) -> None:
    result = subprocess.run(
        [sys.executable, "-c", LINUX_WORKER, f"raise SystemExit({exit_code})"],
        check=True,
        capture_output=True,
        text=True,
        timeout=6,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    receipt = json.loads(result.stdout)
    assert receipt["direct_exit"] == exit_code
    assert receipt["empty"] is True
    assert "ECHILD" in receipt["reason"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux subreaper proof")
@pytest.mark.parametrize("delay,empty", [(0.1, True), (2.3, False)])
def test_real_double_fork_setsid_descendant_is_adopted_and_bounded(
    delay: float,
    empty: bool,
) -> None:
    provider = f"""
import os, time
if os.fork(): os._exit(7)
os.setsid()
if os.fork(): os._exit(0)
time.sleep({delay})
os._exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-c", LINUX_WORKER, provider],
        check=True,
        capture_output=True,
        text=True,
        timeout=7,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    receipt = json.loads(result.stdout)
    assert receipt["direct_exit"] == 7
    assert receipt["empty"] is empty
    assert receipt["elapsed"] < 3
    if not empty:
        assert receipt["elapsed"] >= 2


def test_no_launcher_import_activates_subreaper() -> None:
    source = (Path(__file__).parents[2] / "scripts/spawn.sh").read_text()
    assert "prctl" not in source


def synthetic_stat(pid: int, comm: str, start_time: str) -> str:
    return f"{pid} ({comm}) " + " ".join(["S", *(["0"] * 18), start_time, "0", "0"])


@pytest.mark.parametrize("comm", ["worker", "worker with spaces", "worker ) (name))"])
def test_proc_start_time_uses_field22_after_last_comm_parenthesis(comm: str) -> None:
    assert (
        supervision.parse_start_time(synthetic_stat(2468, comm, "98765"), 2468)
        == "98765"
    )


@pytest.mark.parametrize(
    "data,pid",
    [
        ("", 2468),
        ("2468 (worker) S 0", 2468),
        (synthetic_stat(2468, "worker", "bad"), 2468),
        (synthetic_stat(2468, "worker", "-1"), 2468),
        (synthetic_stat(2468, "worker", "1.5"), 2468),
        (synthetic_stat(1111, "worker", "98765"), 2468),
        (synthetic_stat(0, "worker", "98765"), 0),
    ],
)
def test_malformed_worker_stat_cannot_publish_identity(data: str, pid: int) -> None:
    with pytest.raises(ValueError):
        supervision.parse_start_time(data, pid)


def test_worker_identity_reads_its_own_pid_stat_and_exact_consumer_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "getpid", lambda: 2468)

    def own_stat(path: Path, **kwargs: object) -> str:
        assert path == Path("/proc/2468/stat")
        return synthetic_stat(2468, "worker ) with space", "98765")

    monkeypatch.setattr(Path, "read_text", own_stat)
    identity = supervision.worker_identity()
    assert identity == {"pid": 2468, "start_time": "98765"}
    assert type(identity["pid"]) is int
    assert isinstance(identity["start_time"], str)
