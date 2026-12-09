from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from types import SimpleNamespace

import pytest

from orchestra import child_lifecycle as lifecycle
from orchestra.child_lifecycle import (
    LifecycleError,
    command_for,
    parse_identity,
    reserve,
)


@pytest.fixture(autouse=True)
def forbid_real_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("real process/service interface called")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(
        lifecycle,
        "worker_identity",
        lambda: {
            "pid": 2468,
            "start_time": "98765",
        },
        raising=False,
    )
    monkeypatch.setattr(
        lifecycle,
        "enable_worker_supervision",
        lambda **kwargs: SimpleNamespace(
            enabled=True,
            owner_pid=123,
            reason="synthetic setup",
            finish=lambda: SimpleNamespace(
                empty=False, reason="unknown synthetic descendants"
            ),
        ),
    )


def test_reservation_is_exclusive_and_keeps_prior_evidence(tmp_path: Path) -> None:
    reservation = reserve(tmp_path, "child")
    (reservation / "evidence").write_text("original")
    with pytest.raises(LifecycleError, match="reserved"):
        reserve(tmp_path, "child")
    assert (reservation / "evidence").read_text() == "original"


def test_concurrent_reservation_has_one_winner(tmp_path: Path) -> None:
    def attempt(_: int) -> bool:
        try:
            reserve(tmp_path, "child")
            return True
        except LifecycleError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(8))) == 1


@pytest.mark.parametrize(
    "suffix",
    [
        ".jsonl",
        ".err",
        ".launch",
        ".pid",
        ".pid.pending",
        ".exit",
        ".exit.pending",
    ],
)
def test_existing_evidence_is_not_replaced(tmp_path: Path, suffix: str) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    evidence = logs / f"child{suffix}"
    evidence.write_text("old")
    with pytest.raises(LifecycleError):
        reserve(tmp_path, "child")
    assert evidence.read_text() == "old"


@pytest.mark.parametrize("tool", ["claude", "codex", "pi"])
def test_provider_arguments_preserve_exact_model_and_prompt(tool: str) -> None:
    command = command_for(tool, "model ' $()", "high", "/work space", "task 'x'")
    assert "model ' $()" in command
    assert command[-1] == "task 'x'"
    assert json.loads(json.dumps(command)) == command


@pytest.mark.parametrize(
    "output",
    [
        "",
        "@1",
        "@1|%2|0|3|/socket",
        "@1|%2|12|3|relative",
        "@1|%2|12|3|/socket\nextra",
        "@1_%1_219783_1793117228_/tmp/test.sock\n",
    ],
)
def test_malformed_tmux_identity_fails_closed(output: str) -> None:
    with pytest.raises(LifecycleError):
        parse_identity(output)


def test_tmux_allocated_ids_are_accepted_without_index_guessing() -> None:
    identity = parse_identity("@17|%29|123|456|/tmp/synthetic.sock\n")
    assert identity.window == "@17"
    assert identity.pane == "%29"


def test_launch_persists_identity_before_watcher_and_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    watch = scripts / "watch.sh"
    watch.write_text("synthetic watcher")
    watch.chmod(0o755)
    calls: list[tuple[str, ...]] = []

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        calls.append(args)
        if args[0] == "new-window":
            assert args[args.index("-t") + 1] == "orchestra:"
            assert not (tmp_path / "logs/child.launch/ready.json").exists()
            value = args[args.index("-F") + 1]
            for key, replacement in {
                "window_id": "@17",
                "pane_id": "%29",
                "pid": "123",
                "start_time": "456",
                "socket_path": "/tmp/synthetic.sock",
            }.items():
                value = value.replace("#{" + key + "}", replacement)
            # Executable fake models the normalization observed in real tmux.
            return value.replace(chr(9), "_") + "\n"
        if args[0] == "split-window":
            assert (tmp_path / "logs/child.launch/identity.json").exists()
            assert not (tmp_path / "logs/child.launch/ready.json").exists()
            assert args[args.index("-t") + 1] == "%29"
            raise LifecycleError("synthetic watcher failure")
        return ""

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    lifecycle.launch(tmp_path, "child", "pi", "exact-model", "high", "/work", "a b")
    ready = json.loads((tmp_path / "logs/child.launch/ready.json").read_text())
    assert ready["watcher"] == "failed"
    request = json.loads((tmp_path / "logs/child.launch/request.json").read_text())
    assert request["task"] == str(tmp_path / "a b")
    assert "exact-model" in request["command"]
    assert calls[0][0] == "new-window"
    assert "list-windows" not in [call[0] for call in calls]


def test_malformed_launch_output_never_releases_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lifecycle, "tmux", lambda *a, **kw: "broken")
    with pytest.raises(LifecycleError):
        lifecycle.launch(tmp_path, "child", "claude", "model", "high", "/work", "a")
    reservation = tmp_path / "logs/child.launch"
    assert reservation.is_dir()
    assert not (reservation / "ready.json").exists()


def prepared_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    adapter: dict[str, object] | None = None,
) -> Path:
    reservation = reserve(tmp_path, "child")
    owner = "a" * 32
    lifecycle.write_record(
        reservation / "request.json",
        {
            "slug": "child",
            "tool": "claude",
            "owner": owner,
            "workdir": str(tmp_path),
            "command": ["synthetic-provider", "arg ' $()"],
            "adapter": adapter or {},
        },
    )
    lifecycle.write_record(
        reservation / "identity.json",
        {
            "window": "@17",
            "pane": "%29",
            "server_pid": "123",
            "server_started": "456",
            "socket": "/tmp/synthetic.sock",
            "owner": owner,
        },
    )
    lifecycle.write_record(
        reservation / "ready.json",
        {
            "owner": owner,
            "membership_known": True,
            "panes": ["%29"],
        },
    )

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        assert args[0] == "display-message"
        assert socket == "/tmp/synthetic.sock"
        assert args[args.index("-t") + 1] == "%29"
        return f"@17|%29|123|456|/tmp/synthetic.sock|{owner}\n"

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    monkeypatch.setattr(signal, "signal", lambda *args: signal.SIG_DFL)
    return reservation


@pytest.mark.parametrize("exit_code", [0, 7, -15])
def test_worker_waits_and_records_actual_exit_without_claiming_descendants_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)

    class FakeProcess:
        def wait(self) -> int:
            assert not (reservation / "completion.json").exists()
            return exit_code

    def fake_provider(command: list[str], **kwargs: object) -> FakeProcess:
        assert command == ["synthetic-provider", "arg ' $()"]
        assert json.loads((reservation / "supervision.json").read_text())["enabled"]
        return FakeProcess()

    monkeypatch.setattr(subprocess, "Popen", fake_provider)
    assert lifecycle.worker(reservation) == (exit_code if exit_code >= 0 else 143)
    receipt = json.loads((reservation / "completion.json").read_text())
    assert receipt["provider_exit"] == exit_code
    assert receipt["duration"] >= 0
    assert receipt["window"] == "retained"
    assert receipt["descendants"].startswith("unknown")
    shell_exit = exit_code if exit_code >= 0 else 128 - exit_code
    assert f"EXIT={shell_exit}" in (tmp_path / "logs/child.err").read_text()
    assert (tmp_path / "logs/child.exit").read_text() == f"EXIT={shell_exit}\n"


def test_worker_runs_post_exit_hook_after_durable_receipts_with_actual_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reservation = prepared_worker(
        tmp_path, monkeypatch, adapter={"post_exit": "synthetic-hook"}
    )

    class FakeProcess:
        def wait(self) -> int:
            return 7

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: FakeProcess())
    hook_calls: list[list[str]] = []

    def fake_hook(command: list[str], **kwargs: object) -> SimpleNamespace:
        assert (reservation / "completion.json").is_file()
        assert (tmp_path / "logs/child.exit").read_text() == "EXIT=7\n"
        assert command[-2:] == ["0", "7"]
        hook_calls.append(command)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_hook)

    assert lifecycle.worker(reservation) == 7
    assert hook_calls == [["bash", "-c", "synthetic-hook", "post-exit", "0", "7"]]


@pytest.mark.parametrize(
    "identity",
    [
        "@17|%29|999|456|/tmp/synthetic.sock|" + "a" * 32,
        "@17|%29|123|999|/tmp/synthetic.sock|" + "a" * 32,
        "@17|%29|123|456|/tmp/synthetic.sock|foreign",
        "@18|%29|123|456|/tmp/synthetic.sock|" + "a" * 32,
    ],
)
def test_ownership_mismatch_prohibits_provider_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, identity: str
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    monkeypatch.setattr(lifecycle, "tmux", lambda *args, **kwargs: identity)
    with pytest.raises(LifecycleError, match="ownership"):
        lifecycle.worker(reservation)
    assert not (reservation / "completion.json").exists()


def test_trapped_termination_never_records_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    handlers: dict[int, object] = {}
    forwarded: list[int] = []

    def fake_signal(sig: int, handler: object) -> int:
        handlers[sig] = handler
        return signal.SIG_DFL

    class FakeProcess:
        def wait(self) -> int:
            handler = handlers[signal.SIGTERM]
            assert callable(handler)
            handler(signal.SIGTERM, None)
            return 0

        def send_signal(self, sig: int) -> None:
            forwarded.append(sig)

    monkeypatch.setattr(signal, "signal", fake_signal)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    assert lifecycle.worker(reservation) == 143
    receipt = json.loads((reservation / "completion.json").read_text())
    assert receipt["provider_exit"] == 0
    assert receipt["exit"] == 143
    assert forwarded == [signal.SIGTERM]


def test_receipt_failure_preserves_window_without_exit_success_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)

    class FakeProcess:
        def wait(self) -> int:
            return 0

    def fail_receipt(*args: object) -> None:
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    monkeypatch.setattr(lifecycle, "write_record", fail_receipt)
    with pytest.raises(OSError, match="disk failure"):
        lifecycle.worker(reservation)
    assert not (reservation / "completion.json").exists()
    assert "EXIT=0" not in (tmp_path / "logs/child.err").read_text()


def test_abrupt_wrapper_death_produces_no_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)

    class FakeProcess:
        def wait(self) -> int:
            raise KeyboardInterrupt("synthetic untrappable death")

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    with pytest.raises(KeyboardInterrupt):
        lifecycle.worker(reservation)
    assert not (reservation / "completion.json").exists()


def test_unreleased_handshake_is_bounded_and_never_starts_provider(
    tmp_path: Path,
) -> None:
    with pytest.raises(LifecycleError, match="handshake timed out"):
        lifecycle.wait_ready(tmp_path, timeout=0)


def test_record_is_not_published_when_fsync_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_sync(fd: int) -> None:
        raise OSError("synthetic fsync failure")

    monkeypatch.setattr(os, "fsync", fail_sync)
    with pytest.raises(OSError, match="fsync"):
        lifecycle.write_record(tmp_path / "completion.json", {"provider_exit": 0})
    assert not (tmp_path / "completion.json").exists()


def test_immediate_provider_exit_cannot_beat_watcher_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    watch = scripts / "watch.sh"
    watch.write_text("synthetic watcher")
    watch.chmod(0o755)
    watcher_attempted = Event()
    reservation = tmp_path / "logs/child.launch"
    monkeypatch.setattr(signal, "signal", lambda *args: signal.SIG_DFL)

    class FakeProcess:
        def wait(self) -> int:
            assert watcher_attempted.is_set()
            return 0

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    with ThreadPoolExecutor(max_workers=1) as pool:
        workers = []

        def fake_tmux(*args: str, socket: str | None = None) -> str:
            if args[0] == "new-window":
                workers.append(pool.submit(lifecycle.worker, reservation))
                return "@17|%29|123|456|/tmp/synthetic.sock\n"
            if args[0] == "split-window":
                assert not (reservation / "completion.json").exists()
                watcher_attempted.set()
                return "%30\n"
            if args[0] == "display-message":
                marker = json.loads((reservation / "request.json").read_text())["owner"]
                return f"@17|%29|123|456|/tmp/synthetic.sock|{marker}\n"
            return ""

        monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
        lifecycle.launch(tmp_path, "child", "claude", "model", "high", "/work", "a")
        assert workers[0].result(timeout=2) == 0
        assert json.loads((reservation / "ready.json").read_text())["panes"] == [
            "%29",
            "%30",
        ]


def test_concurrent_launches_leave_index_allocation_to_tmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = Lock()
    windows: list[int] = []

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        assert args[0] != "list-windows"
        if args[0] == "new-window":
            assert args[args.index("-t") + 1] == "orchestra:"
            with lock:
                window = 17 + len(windows)
                windows.append(window)
            return f"@{window}|%{window}|123|456|/tmp/synthetic.sock\n"
        return ""

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(
                lifecycle.launch,
                tmp_path,
                f"child-{i}",
                "claude",
                "model",
                "high",
                "/work",
                "a",
            )
            for i in range(8)
        ]
        for future in futures:
            future.result()
    identities = [
        json.loads(path.read_text())["window"]
        for path in (tmp_path / "logs").glob("*.launch/identity.json")
    ]
    assert len(set(identities)) == 8


def test_launch_quotes_worker_and_watcher_paths_as_single_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "runtime ' $(never-run)"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    watch = scripts / "watch.sh"
    watch.write_text("synthetic")
    watch.chmod(0o755)

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        if args[0] == "new-window":
            command = shlex.split(args[-1])
            assert command[-2:] == ["worker", str(root / "logs/child.launch")]
            return "@17|%29|123|456|/tmp/synthetic.sock\n"
        if args[0] == "split-window":
            assert shlex.split(args[-1]) == [str(watch), "child", "60"]
        return ""

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    lifecycle.launch(root, "child", "pi", "model ' $()", "high", "/work", "a b")


def test_server_replacement_after_provider_exit_preserves_receipt_and_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)

    class FakeProcess:
        def wait(self) -> int:
            monkeypatch.setattr(lifecycle, "tmux", lambda *args, **kw: "foreign")
            return 3

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kw: FakeProcess())
    assert lifecycle.worker(reservation) == 3
    receipt = json.loads((reservation / "completion.json").read_text())
    assert receipt["provider_exit"] == 3
    assert receipt["ownership"] == "unverified"
    assert receipt["window"] == "retained"


@pytest.mark.parametrize("exit_code", [0, 7])
def test_empty_descendant_tree_requests_exact_window_closure_after_receipts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exit_code: int,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    monkeypatch.setattr(
        lifecycle,
        "enable_worker_supervision",
        lambda **kwargs: SimpleNamespace(
            enabled=True,
            owner_pid=123,
            reason="synthetic setup",
            finish=lambda: SimpleNamespace(empty=True, reason="ECHILD"),
        ),
        raising=False,
    )

    class FakeProcess:
        def wait(self) -> int:
            return exit_code

    calls: list[tuple[str, ...]] = []

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        calls.append(args)
        if args[0] == "display-message":
            return "@17|%29|123|456|/tmp/synthetic.sock|" + "a" * 32
        assert args[:4] == ("if-shell", "-F", "-t", "%29")
        assert socket == "/tmp/synthetic.sock"
        assert "kill-window -t @17" in args[-2]
        assert "#{pid}" in args[4] and "#{start_time}" in args[4]
        assert "#{P:#{pane_id} }" in args[4]
        assert (reservation / "completion.json").exists()
        assert f"EXIT={exit_code}" in (tmp_path / "logs/child.err").read_text()
        return "cleanup-requested\n"

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    assert lifecycle.worker(reservation) == exit_code
    receipt = json.loads((reservation / "completion.json").read_text())
    assert receipt["window"] == "cleanup_eligible"
    assert calls[-1][0] == "if-shell"


def synthetic_empty_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        lifecycle,
        "enable_worker_supervision",
        lambda **kwargs: SimpleNamespace(
            enabled=True,
            owner_pid=123,
            reason="synthetic setup",
            finish=lambda: SimpleNamespace(empty=True, reason="ECHILD"),
        ),
    )


def expand_fake_tmux_condition(expression: str, state: dict[str, str]) -> bool:
    """Execute only documented format operators, independent of the builder."""
    expression = expression.replace("#{P:#{pane_id} }", state["pane_sequence"])
    field = re.compile(r"#\{([^{}]*)\}")

    def expand(match: re.Match[str]) -> str:
        value = match[1]
        if value.startswith(("==:", "&&:")):
            operator, values = value.split(":", 1)
            left, right = values.split(",", 1)
            return str(
                int(
                    left == right
                    if operator == "=="
                    else left not in ("", "0") and right not in ("", "0")
                )
            )
        return state[value]

    while field.search(expression):
        expression = field.sub(expand, expression)
    assert "#{" not in expression
    return expression not in ("", "0")


@pytest.mark.parametrize(
    "change",
    [
        None,
        "server",
        "started",
        "window",
        "marker",
        "extra-pane",
        "replaced-pane",
        "worker-pane",
    ],
)
def test_atomic_conditional_executes_kill_only_for_exact_original_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str | None,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    ready = json.loads((reservation / "ready.json").read_text())
    ready["panes"] = ["%29", "%30"]
    (reservation / "ready.json").write_text(json.dumps(ready))
    synthetic_empty_tree(monkeypatch)
    state = {
        "pid": "123",
        "start_time": "456",
        "window_id": "@17",
        "pane_id": "%29",
        "@orchestra_owner": "a" * 32,
        "window_panes": "2",
        "pane_sequence": "%29 %30 ",
    }
    changes = {
        "server": ("pid", "999"),
        "started": ("start_time", "999"),
        "window": ("window_id", "@99"),
        "marker": ("@orchestra_owner", "foreign"),
        "extra-pane": ("pane_sequence", "%29 %30 %99 "),
        "replaced-pane": ("pane_sequence", "%29 %99 "),
        "worker-pane": ("pane_id", "%99"),
    }
    killed: list[str] = []

    class FakeProcess:
        def wait(self) -> int:
            return 7

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        # All independent prechecks see the ORIGINAL state; mutation occurs
        # immediately before server-side execution, exercising the late race.
        if args[0] == "display-message":
            return "@17|%29|123|456|/tmp/synthetic.sock|" + "a" * 32
        assert args[:4] == ("if-shell", "-F", "-t", "%29")
        assert socket == "/tmp/synthetic.sock"
        assert args[-2] == "display-message -p cleanup-requested ; kill-window -t @17"
        assert args[-1] == "display-message -p cleanup-rejected"
        if change is not None:
            key, value = changes[change]
            state[key] = value
        if change == "extra-pane":
            state["window_panes"] = "3"
        if expand_fake_tmux_condition(args[4], state):
            killed.append("@17")
            return "cleanup-requested\n"
        return "cleanup-rejected\n"

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    assert lifecycle.worker(reservation) == 7
    result = json.loads((reservation / "cleanup-result.json").read_text())
    assert result["confirmed_closed"] is False
    assert result["state"] == ("requested" if change is None else "rejected")
    assert killed == (["@17"] if change is None else [])


def test_setup_unavailable_retains_and_never_starts_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    monkeypatch.setattr(
        lifecycle,
        "enable_worker_supervision",
        lambda **kwargs: SimpleNamespace(
            enabled=False, owner_pid=123, reason="synthetic unavailable"
        ),
    )
    assert lifecycle.worker(reservation) == 2
    assert (
        json.loads((reservation / "supervision.json").read_text())["enabled"] is False
    )
    assert not (reservation / "completion.json").exists()


@pytest.mark.parametrize("stage", ["receipt", "directory", "legacy-exit"])
def test_completion_persistence_failure_prevents_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    synthetic_empty_tree(monkeypatch)
    original_write = lifecycle.write_record
    original_sync = lifecycle.sync_directory

    class FakeProcess:
        def wait(self) -> int:
            return 0

    def write(path: Path, record: dict[str, object]) -> None:
        if stage == "receipt" and path.name == "completion.json":
            raise OSError("synthetic receipt failure")
        original_write(path, record)

    def sync(path: Path) -> None:
        if stage == "directory" and (reservation / "completion.json").exists():
            raise OSError("synthetic directory failure")
        original_sync(path)

    original_fsync = os.fsync

    def fsync(fd: int) -> None:
        if stage == "legacy-exit" and (reservation / "completion.json").exists():
            # Let completion's directory sync succeed; fail legacy stderr sync.
            import stat

            if stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("synthetic legacy EXIT failure")
        original_fsync(fd)

    monkeypatch.setattr(lifecycle, "write_record", write)
    monkeypatch.setattr(lifecycle, "sync_directory", sync)
    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    with pytest.raises(OSError, match="synthetic"):
        lifecycle.worker(reservation)
    assert not (reservation / "cleanup-request.json").exists()


def test_tmux_failure_never_records_successful_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    synthetic_empty_tree(monkeypatch)

    class FakeProcess:
        def wait(self) -> int:
            return 7

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        if args[0] == "display-message":
            return "@17|%29|123|456|/tmp/synthetic.sock|" + "a" * 32
        raise LifecycleError("synthetic tmux unavailable")

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProcess())
    assert lifecycle.worker(reservation) == 7
    result = json.loads((reservation / "cleanup-result.json").read_text())
    assert result["state"] == "failed"
    assert result["confirmed_closed"] is False


@pytest.mark.parametrize("panes", [["%29", []], ["%29", {}], ["%29", "%29"], None])
def test_malformed_pane_membership_is_rejected_without_exception(panes: object) -> None:
    assert lifecycle.valid_panes(panes, "%29") is False


def test_tmux_visible_transport_delimiter_preserves_socket_with_delimiters() -> None:
    # Real tmux new-window normalizes control tabs to underscores. A visible
    # delimiter and bounded split preserve a pipe occurring inside socket paths.
    identity = parse_identity("@1|%1|219783|1793117228|/tmp/probe_|socket.sock\n")
    assert identity.window == "@1"
    assert identity.socket == "/tmp/probe_|socket.sock"
    assert chr(9) not in lifecycle.IDENTITY_FORMAT


def test_owner_suffix_preserves_visible_delimiters_inside_socket_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = "@1|%1|219783|1793117228|/tmp/probe_|socket.sock"
    identity = parse_identity(output)
    marker = "a" * 32

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        assert socket == "/tmp/probe_|socket.sock"
        return output + "|" + marker + "\n"

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    lifecycle.verify_owned(identity, marker)


@pytest.mark.parametrize("symlink", [False, True])
def test_existing_pid_sidecar_blocks_before_any_tmux(
    tmp_path: Path,
    symlink: bool,
) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    sidecar = logs / "child.pid"
    if symlink:
        sidecar.symlink_to(tmp_path / "missing-identity")
    else:
        sidecar.write_text('{"pid":999,"start_time":"123"}\n')
    with pytest.raises(LifecycleError, match="existing evidence"):
        lifecycle.launch(tmp_path, "child", "claude", "model", "high", "/work", "task")
    assert sidecar.is_symlink() if symlink else '"pid":999' in sidecar.read_text()


@pytest.mark.parametrize(
    "source,legacy,selected,fail",
    [
        (True, None, "scripts", False),
        (None, True, "bin", False),
        (True, True, "scripts", False),
        (False, True, "bin", False),
        (False, False, None, False),
        (None, None, None, False),
        (True, True, "scripts", True),
        (None, True, "bin", True),
    ],
)
def test_watcher_chooses_first_executable_source_then_legacy_without_failure_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: bool | None,
    legacy: bool | None,
    selected: str | None,
    fail: bool,
) -> None:
    for layout, executable in (("scripts", source), ("bin", legacy)):
        if executable is not None:
            directory = tmp_path / layout
            directory.mkdir()
            watch = directory / "watch.sh"
            watch.write_text("synthetic watcher")
            watch.chmod(0o755 if executable else 0o644)
    splits: list[tuple[str, ...]] = []

    def fake_tmux(*args: str, socket: str | None = None) -> str:
        if args[0] == "new-window":
            return "@17|%29|123|456|/tmp/synthetic.sock\n"
        if args[0] == "split-window":
            splits.append(args)
            assert shlex.split(args[-1]) == [
                str(tmp_path / str(selected) / "watch.sh"),
                "child",
                "60",
            ]
            if fail:
                raise LifecycleError("synthetic watcher launch failure")
            return "%30\n"
        return ""

    monkeypatch.setattr(lifecycle, "tmux", fake_tmux)
    lifecycle.launch(tmp_path, "child", "claude", "model", "high", "/work", "task")
    ready = json.loads((tmp_path / "logs/child.launch/ready.json").read_text())
    assert len(splits) == (0 if selected is None else 1)
    assert ready["watcher"] == (
        "absent" if selected is None else "failed" if fail else "attempted"
    )
    assert ready["membership_known"] is (not fail)
    assert ready["panes"] == (["%29", "%30"] if selected and not fail else ["%29"])


def test_worker_pid_sidecar_is_durable_before_provider_and_is_not_provider_pid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    sidecar = tmp_path / "logs/child.pid"
    synced: list[Path] = []
    original_sync = lifecycle.sync_directory

    def sync(path: Path) -> None:
        original_sync(path)
        synced.append(path)

    class FakeProcess:
        pid = 5555

        def wait(self) -> int:
            return 7

    def provider(*args: object, **kwargs: object) -> FakeProcess:
        identity = json.loads(sidecar.read_text())
        assert identity == {"pid": 2468, "start_time": "98765"}
        assert type(identity["pid"]) is int and identity["pid"] != FakeProcess.pid
        assert synced[-1] == sidecar.parent
        assert (reservation / "supervision.json").exists()
        return FakeProcess()

    monkeypatch.setattr(lifecycle, "sync_directory", sync)
    monkeypatch.setattr(subprocess, "Popen", provider)
    assert lifecycle.worker(reservation) == 7


@pytest.mark.parametrize("symlink", [False, True])
def test_sidecar_collision_after_reservation_never_overwrites_or_starts_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    symlink: bool,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    sidecar = tmp_path / "logs/child.pid"
    if symlink:
        sidecar.symlink_to(tmp_path / "missing-old-identity")
    else:
        sidecar.write_text("old identity")
    with pytest.raises(FileExistsError):
        lifecycle.worker(reservation)
    assert sidecar.is_symlink() if symlink else sidecar.read_text() == "old identity"
    assert not (reservation / "completion.json").exists()


@pytest.mark.parametrize(
    "failure", ["identity-read", "identity-parse", "file-sync", "directory-sync"]
)
def test_worker_identity_or_publication_failure_prohibits_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    reservation = prepared_worker(tmp_path, monkeypatch)
    sidecar = tmp_path / "logs/child.pid"
    publishing = False
    original_write = lifecycle.write_record
    original_fsync = os.fsync
    original_sync = lifecycle.sync_directory

    def identity() -> dict[str, object]:
        if failure == "identity-read":
            raise OSError("synthetic identity read failure")
        if failure == "identity-parse":
            raise ValueError("synthetic identity parse failure")
        return {"pid": 2468, "start_time": "98765"}

    def write(path: Path, record: dict[str, object]) -> None:
        nonlocal publishing
        publishing = path == sidecar
        original_write(path, record)

    def fsync(fd: int) -> None:
        if publishing and failure == "file-sync":
            raise OSError("synthetic identity file sync failure")
        original_fsync(fd)

    def sync(path: Path) -> None:
        if publishing and failure == "directory-sync":
            raise OSError("synthetic identity directory sync failure")
        original_sync(path)

    monkeypatch.setattr(lifecycle, "worker_identity", identity)
    monkeypatch.setattr(lifecycle, "write_record", write)
    monkeypatch.setattr(lifecycle, "sync_directory", sync)
    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises((OSError, ValueError), match="synthetic identity"):
        lifecycle.worker(reservation)
    assert not (reservation / "completion.json").exists()
    assert not (reservation / "cleanup-request.json").exists()
