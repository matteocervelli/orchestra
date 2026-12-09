"""Bounded launcher protocol; no scheduler, runtime discovery or reaping."""

from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import uuid
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TextIO, cast

from orchestra.child_supervision import (
    Supervision,
    enable_worker_supervision,
    worker_identity,
)


class LifecycleError(RuntimeError):
    """A launch cannot safely advance; retain its evidence."""


@dataclass(frozen=True)
class Identity:
    window: str
    pane: str
    server_pid: str
    server_started: str
    socket: str


def validate(slug: str, tool: str) -> None:
    if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,126}[A-Za-z0-9])?", slug) is None:
        raise LifecycleError("invalid slug")
    if tool not in {"claude", "codex", "pi"}:
        raise LifecycleError(f"unsupported tool: {tool}")


def command_for(
    tool: str, model: str, effort: str, workdir: str, prompt: str
) -> list[str]:
    validate("command", tool)
    if tool == "claude":
        return [
            "claude",
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            model,
            "--effort",
            effort,
            "--dangerously-skip-permissions",
            prompt,
        ]
    if tool == "codex":
        return [
            "zsh",
            "-c",
            'source ~/.config/shell/functions.sh && codexdanger "$@"',
            "codexdanger",
            "exec",
            "--json",
            "-m",
            model,
            "-c",
            f'model_reasoning_effort="{effort}"',
            "-C",
            workdir,
            prompt,
        ]
    return ["zsh", "-ic", 'pidanger --model "$1" -p "$2"', "pidanger", model, prompt]


def write_record(path: Path, record: dict[str, object]) -> None:
    """Exclusive durable record: partial writes never become a valid receipt."""
    payload = json.dumps(record, ensure_ascii=False) + "\n"
    pending = path.with_name(path.name + ".pending")
    with pending.open("x", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    # Hard-link publication is atomic and refuses an existing destination.
    # Keep the pending inode as diagnostic evidence, even on failure.
    os.link(pending, path)
    sync_directory(path.parent)


def write_exit_receipt(path: Path, exit_code: int) -> None:
    pending = path.with_name(path.name + ".pending")
    descriptor = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(f"EXIT={exit_code}\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.link(pending, path)
    sync_directory(path.parent)


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reserve(root: Path, slug: str) -> Path:
    validate(slug, "claude")
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    reservation = logs / f"{slug}.launch"
    try:
        reservation.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise LifecycleError(f"slug already reserved: {slug}") from exc
    for suffix in (".pid", ".pid.pending", ".exit", ".exit.pending"):
        if os.path.lexists(logs / f"{slug}{suffix}"):
            raise LifecycleError(f"existing evidence: {slug}{suffix}")
    for suffix in (".jsonl", ".err"):
        path = logs / f"{slug}{suffix}"
        try:
            with path.open("x", encoding="utf-8"):
                pass
        except FileExistsError as exc:
            raise LifecycleError(f"existing evidence: {path.name}") from exc
    return reservation


def parse_identity(output: str) -> Identity:
    fields = output.removesuffix("\n").split("|", 4)
    patterns = (r"@[0-9]+", r"%[0-9]+", r"[1-9][0-9]*", r"[1-9][0-9]*")
    if len(fields) != 5 or any(
        re.fullmatch(pattern, value) is None
        for pattern, value in zip(patterns, fields[:4], strict=True)
    ):
        raise LifecycleError("malformed tmux identity")
    if not fields[4].startswith("/") or any(c in fields[4] for c in "\r\n\0"):
        raise LifecycleError("malformed tmux socket identity")
    return Identity(*fields)


# tmux new-window sanitizes control characters, including tabs, to underscores.
# A visible separator and bounded split keep arbitrary separators in socket paths.
IDENTITY_FORMAT = "#{window_id}|#{pane_id}|#{pid}|#{start_time}|#{socket_path}"


def tmux(*args: str, socket: str | None = None) -> str:
    prefix = ["tmux"] if socket is None else ["tmux", "-S", socket]
    try:
        result = subprocess.run(
            [*prefix, *args], check=True, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LifecycleError("tmux command failed") from exc
    return result.stdout


def identity_record(identity: Identity, marker: str) -> dict[str, object]:
    return {**asdict(identity), "owner": marker}


def prepare_manifest_adapter(
    root: Path, slug: str, tool: str, inbox: str, area: str
) -> dict[str, object]:
    if not inbox or not area:
        return {}
    script = Path(__file__).resolve().parents[2] / "scripts/lane_manifest.py"
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                "begin",
                str(root / "logs"),
                str(root / "logs" / f"{slug}.jsonl"),
                area,
                tool,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        key, device, inode = result.stdout.split()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise LifecycleError("manifest preparation failed") from exc
    return {
        "manifest": {
            "inbox": inbox,
            "key": key,
            "area": area,
            "provider": tool,
            "device": int(device),
            "inode": int(inode),
        }
    }


def launch(
    root: Path,
    slug: str,
    tool: str,
    model: str,
    effort: str,
    workdir: str,
    task: str,
    *,
    provider_command: list[str] | None = None,
    metadata_extra: dict[str, str] | None = None,
    manifest_inbox: str = "",
    manifest_area: str = "",
    post_exit: str = "",
) -> None:
    validate(slug, tool)
    root = root.resolve()
    task_path = Path(task)
    if not task_path.is_absolute():
        task_path = root / task_path
    task = str(task_path.resolve())
    reservation = reserve(root, slug)
    prompt = (
        f"Read the task file {task} and do it. You are a non-interactive child "
        "of the orchestrator (away mode): never wait for input; if blocked, "
        "say so in your final report."
    )
    metadata: dict[str, object] = {
        "slug": slug,
        "tool": tool,
        "model": model,
        "effort": effort,
        "workdir": workdir,
        "task": task,
        "start": int(time.time()),
    }
    if metadata_extra:
        metadata.update(metadata_extra)
    marker = uuid.uuid4().hex
    adapter: dict[str, object] = {"post_exit": post_exit}
    adapter.update(
        prepare_manifest_adapter(root, slug, tool, manifest_inbox, manifest_area)
    )
    write_record(
        reservation / "request.json",
        {
            **metadata,
            "owner": marker,
            "command": provider_command
            if provider_command is not None
            else command_for(tool, model, effort, workdir, prompt),
            "adapter": adapter,
        },
    )
    helper = Path(__file__).resolve().parents[2] / "scripts/child-wrapper.py"
    command = shlex.join([sys.executable, str(helper), "worker", str(reservation)])
    identity = parse_identity(
        tmux(
            "new-window",
            "-d",
            "-P",
            "-F",
            IDENTITY_FORMAT,
            "-t",
            "orchestra:",
            "-n",
            slug,
            "-c",
            workdir,
            command,
        )
    )
    write_record(reservation / "identity.json", identity_record(identity, marker))
    tmux(
        "set-option",
        "-w",
        "-t",
        identity.window,
        "@orchestra_owner",
        marker,
        socket=identity.socket,
    )
    tmux(
        "set-option",
        "-w",
        "-t",
        identity.window,
        "remain-on-exit",
        "on",
        socket=identity.socket,
    )
    # Publish compatibility metadata before the bounded worker handshake is released.
    with (root / "logs/spawns.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(metadata, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    watcher = "absent"
    panes = [identity.pane]
    membership_known = True
    watch = next(
        (
            root / layout / "watch.sh"
            for layout in ("scripts", "bin")
            if os.access(root / layout / "watch.sh", os.X_OK)
        ),
        None,
    )
    if watch is not None:
        watcher = "attempted"
        try:
            pane = tmux(
                "split-window",
                "-d",
                "-P",
                "-F",
                "#{pane_id}",
                "-v",
                "-l",
                "85%",
                "-t",
                identity.pane,
                shlex.join([str(watch), slug, "60"]),
                socket=identity.socket,
            ).removesuffix("\n")
            if re.fullmatch(r"%[0-9]+", pane) is None or pane == identity.pane:
                raise LifecycleError("watcher pane identity unavailable")
            panes.append(pane)
        except LifecycleError:
            watcher = "failed"
            membership_known = False
    write_record(
        reservation / "ready.json",
        {
            "owner": marker,
            "watcher": watcher,
            "panes": panes,
            "membership_known": membership_known,
        },
    )


def read_record(path: Path) -> dict[str, object]:
    with path.open("r", encoding="utf-8") as handle:
        value: object = json.loads(handle.read(1024 * 1024))
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise LifecycleError("malformed launch record")
    return value


def prepared_values(
    config: dict[str, object],
) -> tuple[list[str], dict[str, str], str, str, str]:
    return (
        prepared_command(config.get("command")),
        prepared_metadata(config.get("metadata", {})),
        prepared_string(config.get("manifest_inbox", "")),
        prepared_string(config.get("manifest_area", "")),
        prepared_string(config.get("post_exit", "")),
    )


def prepared_command(value: object) -> list[str]:
    command = value
    if not isinstance(command, list) or not command:
        raise LifecycleError("invalid prepared launch config")
    if not all(isinstance(arg, str) for arg in command):
        raise LifecycleError("invalid prepared launch config")
    return cast(list[str], command)


def prepared_metadata(value: object) -> dict[str, str]:
    metadata = value
    if not isinstance(metadata, dict) or not all(
        key in {"worker", "worker_report", "handoff"} and isinstance(value, str)
        for key, value in metadata.items()
    ):
        raise LifecycleError("invalid prepared launch config")
    return cast(dict[str, str], metadata)


def prepared_string(value: object) -> str:
    if not isinstance(value, str):
        raise LifecycleError("invalid prepared launch config")
    return value


def launch_prepared(
    root: Path,
    slug: str,
    tool: str,
    model: str,
    effort: str,
    workdir: str,
    task: str,
    config_path: Path,
) -> None:
    config = read_record(config_path)
    config_path.unlink()
    command, metadata, manifest_inbox, manifest_area, post_exit = prepared_values(
        config
    )
    launch(
        root,
        slug,
        tool,
        model,
        effort,
        workdir,
        task,
        provider_command=command,
        metadata_extra=metadata,
        manifest_inbox=manifest_inbox,
        manifest_area=manifest_area,
        post_exit=post_exit,
    )


def wait_ready(reservation: Path, timeout: float = 45) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return read_record(reservation / "ready.json")
        except (FileNotFoundError, json.JSONDecodeError):
            time.sleep(0.05)
    raise LifecycleError("launch handshake timed out; provider not started")


def verify_owned(identity: Identity, marker: str) -> None:
    output = tmux(
        "display-message",
        "-p",
        "-t",
        identity.pane,
        IDENTITY_FORMAT + "|#{@orchestra_owner}",
        socket=identity.socket,
    ).removesuffix("\n")
    fields = output.rsplit("|", 1)
    if len(fields) != 2 or fields[1] != marker or parse_identity(fields[0]) != identity:
        raise LifecycleError("window/server ownership unverified; keep window")


def valid_panes(panes: object, worker_pane: str) -> bool:
    return (
        isinstance(panes, list)
        and 1 <= len(panes) <= 2
        and panes[0] == worker_pane
        and all(
            isinstance(pane, str) and re.fullmatch(r"%[0-9]+", pane) for pane in panes
        )
        and len(set(panes)) == len(panes)
    )


def cleanup_condition(identity: Identity, marker: str, panes: list[str]) -> str:
    parse_identity("|".join(asdict(identity).values()))
    if re.fullmatch(r"[0-9a-f]{32}", marker) is None or not valid_panes(
        panes, identity.pane
    ):
        raise LifecycleError("invalid cleanup ownership or pane set")
    expected = [
        ("#{pid}", identity.server_pid),
        ("#{start_time}", identity.server_started),
        ("#{window_id}", identity.window),
        ("#{pane_id}", identity.pane),
        ("#{@orchestra_owner}", marker),
        ("#{window_panes}", str(len(panes))),
        ("#{P:#{pane_id} }", " ".join(panes) + " "),
    ]
    conditions = [f"#{{==:{field},{value}}}" for field, value in expected]
    condition = conditions[0]
    for extra in conditions[1:]:
        condition = f"#{{&&:{condition},{extra}}}"
    return condition


def request_cleanup(
    reservation: Path,
    identity: Identity,
    marker: str,
    panes: list[str],
) -> None:
    condition = cleanup_condition(identity, marker, panes)
    write_record(
        reservation / "cleanup-request.json",
        {
            "state": "prepared",
            "window": identity.window,
            "owner": marker,
            "panes": panes,
            "confirmed_closed": False,
        },
    )
    try:
        output = tmux(
            "if-shell",
            "-F",
            "-t",
            identity.pane,
            condition,
            f"display-message -p cleanup-requested ; kill-window -t {identity.window}",
            "display-message -p cleanup-rejected",
            socket=identity.socket,
        ).strip()
        state = {"cleanup-requested": "requested", "cleanup-rejected": "rejected"}.get(
            output, "failed"
        )
    except LifecycleError:
        state = "failed"
    # The real worker may die in its own teardown before reaching this point.
    # Even a surviving successful client proves a request, not confirmed closure.
    write_record(
        reservation / "cleanup-result.json",
        {
            "state": state,
            "window": identity.window,
            "confirmed_closed": False,
        },
    )


def worker_identity_from(record: dict[str, object]) -> Identity:
    fields = [
        record.get(key)
        for key in ("window", "pane", "server_pid", "server_started", "socket")
    ]
    if not all(isinstance(field, str) for field in fields):
        raise LifecycleError("invalid identity record")
    return parse_identity("|".join(str(field) for field in fields))


def worker_command_from(request: dict[str, object]) -> tuple[list[str], str, str]:
    command = request.get("command")
    workdir = request.get("workdir")
    slug = request.get("slug")
    if not isinstance(command, list) or not command:
        raise LifecycleError("invalid provider request")
    if not all(isinstance(arg, str) for arg in command):
        raise LifecycleError("invalid provider request")
    if not isinstance(workdir, str) or not isinstance(slug, str):
        raise LifecycleError("invalid provider request")
    return command, workdir, slug


def worker(reservation: Path, *, dedicated_worker: bool = False) -> int:
    ready = wait_ready(reservation)
    request = read_record(reservation / "request.json")
    record = read_record(reservation / "identity.json")
    marker = request.get("owner")
    if not isinstance(marker, str) or re.fullmatch(r"[0-9a-f]{32}", marker) is None:
        raise LifecycleError("invalid ownership marker")
    if ready.get("owner") != marker or record.get("owner") != marker:
        raise LifecycleError("handshake ownership mismatch")
    identity = worker_identity_from(record)
    command, workdir, slug = worker_command_from(request)
    validate(slug, str(request.get("tool")))
    verify_owned(identity, marker)
    supervision = enable_worker_supervision(dedicated_worker=dedicated_worker)
    write_record(
        reservation / "supervision.json",
        {
            "enabled": supervision.enabled,
            "reason": supervision.reason,
            "owner_pid": supervision.owner_pid,
        },
    )
    if not supervision.enabled:
        return 2
    write_record(reservation.parent / f"{slug}.pid", worker_identity())
    return run_provider(
        reservation,
        command,
        workdir,
        slug,
        identity,
        marker,
        supervision,
        ready,
        request.get("adapter"),
    )


def run_provider(
    reservation: Path,
    command: list[str],
    workdir: str,
    slug: str,
    identity: Identity,
    marker: str,
    supervision: Supervision,
    ready: dict[str, object],
    adapter: object = None,
) -> int:
    interrupted: list[int] = []
    started = time.monotonic()
    with (
        (reservation.parent / f"{slug}.jsonl").open("a") as output,
        (reservation.parent / f"{slug}.err").open("a") as errors,
        open(os.devnull) as input_file,
    ):
        process = subprocess.Popen(
            command,
            cwd=workdir,
            stdin=input_file,
            stdout=output,
            stderr=errors,
            start_new_session=True,
        )

        def terminate(signum: int, _frame: object) -> None:
            interrupted.append(signum)
            with suppress(ProcessLookupError):
                process.send_signal(signum)

        previous = {
            sig: signal.signal(sig, terminate)
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
        }
        try:
            actual_exit = process.wait()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
        duration = max(0.0, time.monotonic() - started)
        exit_code = normalized_exit(actual_exit, interrupted)
        proof = supervision.finish()
        # No subprocess may run between sole-provider start and this drain.
        ownership = provider_ownership(identity, marker)
        panes = ready.get("panes")
        eligible = cleanup_is_eligible(proof, ownership, interrupted, ready, identity)
        write_record(
            reservation / "completion.json",
            {
                "owner": marker,
                "provider_exit": actual_exit,
                "exit": exit_code,
                "duration": duration,
                "interrupted": interrupted,
                "ownership": ownership,
                "window": "cleanup_eligible" if eligible else "retained",
                "descendants": proof.reason,
                "descendants_empty": proof.empty,
                "pane_membership_known": ready.get("membership_known") is True,
            },
        )
        errors.write(f"wall={int(duration)}\nEXIT={exit_code}\n")
        if not eligible:
            errors.write(
                f"window retained: {proof.reason}; ownership={ownership}; "
                f"pane_membership_known={ready.get('membership_known')}\n"
            )
        errors.flush()
        os.fsync(errors.fileno())
        sync_directory(reservation.parent)
        write_exit_receipt(reservation.parent / f"{slug}.exit", exit_code)
        run_adapter_hooks(reservation, adapter, int(duration), exit_code, errors)
        if eligible:
            assert isinstance(panes, list)
            request_cleanup(reservation, identity, marker, panes)
    return exit_code


def normalized_exit(actual_exit: int, interrupted: list[int]) -> int:
    exit_code = actual_exit if actual_exit >= 0 else 128 - actual_exit
    return 128 + interrupted[0] if not exit_code and interrupted else exit_code


def provider_ownership(identity: Identity, marker: str) -> str:
    try:
        verify_owned(identity, marker)
    except LifecycleError:
        return "unverified"
    return "verified"


def cleanup_is_eligible(
    proof: object,
    ownership: str,
    interrupted: list[int],
    ready: dict[str, object],
    identity: Identity,
) -> bool:
    return bool(
        getattr(proof, "empty", False)
        and ownership == "verified"
        and not interrupted
        and ready.get("membership_known") is True
        and valid_panes(ready.get("panes"), identity.pane)
    )


def run_adapter_hooks(
    reservation: Path,
    adapter: object,
    duration: int,
    exit_code: int,
    errors: TextIO,
) -> None:
    if not isinstance(adapter, dict):
        return
    manifest = adapter.get("manifest")
    if isinstance(manifest, dict):
        required = ("inbox", "key", "area", "provider", "device", "inode")
        if all(isinstance(manifest.get(key), (str, int)) for key in required):
            script = Path(__file__).resolve().parents[2] / "scripts/lane_manifest.py"
            command = [
                sys.executable,
                "-B",
                str(script),
                "finish",
                str(reservation.parent),
                str(manifest["inbox"]),
                str(manifest["key"]),
                str(manifest["area"]),
                str(manifest["provider"]),
                str(manifest["device"]),
                str(manifest["inode"]),
                str(duration),
                str(exit_code),
            ]
            result = subprocess.run(command, check=False, timeout=10)
            if result.returncode:
                errors.write(f"manifest hook failed: {result.returncode}\n")
    post_exit = adapter.get("post_exit")
    if isinstance(post_exit, str) and post_exit:
        result = subprocess.run(
            ["bash", "-c", post_exit, "post-exit", str(duration), str(exit_code)],
            check=False,
            timeout=10,
        )
        if result.returncode:
            errors.write(f"post-exit hook failed: {result.returncode}\n")
    errors.flush()


def main(args: list[str]) -> int:
    try:
        if len(args) == 2 and args[0] == "worker":
            return worker(Path(args[1]), dedicated_worker=True)
        if len(args) == 8 and args[0] == "launch":
            launch(Path(args[1]), *args[2:])
            print(
                f"spawned orchestra:{args[2]} ({args[3]} {args[4]} {args[5]}) "
                f"in {args[6]}"
            )
            return 0
        if len(args) == 9 and args[0] == "launch-prepared":
            launch_prepared(
                Path(args[1]),
                args[2],
                args[3],
                args[4],
                args[5],
                args[6],
                args[7],
                Path(args[8]),
            )
            print(
                f"spawned orchestra:{args[2]} ({args[3]} {args[4]} {args[5]}) "
                f"in {args[6]}"
            )
            return 0
        raise LifecycleError("invalid child-wrapper arguments")
    except (LifecycleError, OSError, ValueError) as exc:
        print(f"launcher: {exc}", file=sys.stderr)
        return 2
